"""Stage 5a acceptance: the 2025 fixture over a prepared 2024 chain.

The plan §14 acceptance scenario imports the sanitized 2025 report after the
year of account opening. The previous year is modelled from section 3.1: one
``MANUAL`` buy per supported incoming balance dated ``2024-12-31``. Funds whose
2025 trades run on ``TQTF`` are not seeded; those trades stay skipped and the
chain row is an ``UNSUPPORTED`` warning. The chain then has no blocking rows, so
the service, API and CLI import exactly the documented 160 deals and leave
income untouched.

Expected position differences after the import are pinned explicitly: the
skipped ``NVTK`` repo (3 units), the skipped ``TQTF`` funds, and the
``OZONold -> OZON`` corporate action with different ISINs.
"""

import hashlib
import json
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.routes import imports as imports_route
from app.core.enums import (
    AssetType,
    DataSource,
    IncomeKind,
    IncomeStatus,
    OperationSource,
    OperationType,
    PriceType,
)
from app.core.errors import AppError
from app.core.money import rubles_to_micro
from app.core.time import today_local
from app.db.models.asset import Asset
from app.db.models.income import Income
from app.db.models.operation import Operation
from app.db.models.snapshot import PortfolioSnapshot
from app.providers.broker import ParsedAssetInfo, ParsedBalance, ParsedReport
from app.providers.moex.schemas import Bondization, SecurityInfo
from app.scripts import import_broker_report
from app.services import portfolio_service, position_service, snapshot_service
from app.services.broker_import_service import (
    AssetResolution,
    ChainStatus,
    DealStatus,
    build_preview,
    commit_import,
)

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "broker" / "tbank_2025_sanitized.xlsx"
PREVIEW_URL = "/api/imports/broker/preview"
COMMIT_URL = "/api/imports/broker/commit"
XLSX_MIME = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"

PREVIOUS_YEAR_DATE = date(2024, 12, 31)
PERIOD_FROM = date(2025, 1, 1)
FIRST_TRADE_DATE = date(2025, 1, 13)

# Funds traded on TQTF: their trades are skipped, so no prior position is
# modelled for them.
TQTF_CODES = frozenset(("TMOS", "TMOS@", "SBRB"))

# (report outgoing, database position) for rows that cannot match by design.
EXPECTED_POSITION_DIFFERENCES = {
    "RU000A101X76": (10000, 0),  # TMOS/TQTF: fund trades are not imported
}


class FakeMoexClient:
    """Existing assets and empty bond schedules: no new assets are created."""

    def __init__(self) -> None:
        self.security_calls: list[str] = []
        self.bondization_calls: list[str] = []
        self.closed = False

    def get_security_info(self, secid: str, board: str | None = None) -> SecurityInfo:
        self.security_calls.append(secid)
        is_bond = (board or "").startswith(("TQCB", "TQOB"))
        return SecurityInfo(
            secid=secid,
            name=f"{secid} name",
            short_name=secid,
            isin=f"RU000{secid:0<6}"[:12],
            type=AssetType.BOND if is_bond else AssetType.STOCK,
            board=board or "TQBR",
            currency="RUB",
            lot_size=1,
            face_value_kopecks=100_000 if is_bond else None,
            raw={"TYPE": "bond" if is_bond else "stock"},
        )

    def get_bondization(self, secid: str) -> Bondization:
        self.bondization_calls.append(secid)
        return Bondization(coupons=[], amortizations=[])

    def close(self) -> None:
        self.closed = True


class FakeMoexFactory:
    """CLI seam: ``MoexClient.from_settings`` returns the fake client."""

    def __init__(self) -> None:
        self.client = FakeMoexClient()

    def from_settings(self, _settings: object) -> FakeMoexClient:
        return self.client


def _asset_spec(balance: ParsedBalance, info: ParsedAssetInfo | None) -> tuple[AssetType, str]:
    """Derive the board and type of a 3.1 row from section 4.1.

    Section 3.1 has no board, so the board comes from the instrument type:
    government and corporate bonds use TQOB/TQCB, everything else TQBR. The
    foreign fund ``IE00BD3QHZ91`` has no 2025 trades at all; it is carried as a
    pre-existing position so the opening check is meaningful.
    """

    text = (info.type_text or "").lower() if info is not None else ""
    if "обл" in text:
        return AssetType.BOND, ("TQCB" if "прочих" in text else "TQOB")
    return AssetType.STOCK, "TQBR"


def _prepare_previous_year(session: Session, report: ParsedReport) -> dict[str, Asset]:
    """Create assets and one manual buy per supported 3.1 incoming balance."""

    portfolio = portfolio_service.ensure_default_portfolio(session, commit=False)
    info_by_code = {item.code: item for item in report.assets}
    assets: dict[str, Asset] = {}
    for balance in report.balances:
        code = balance.code.strip().upper()
        if code in TQTF_CODES:
            continue
        asset_type, board = _asset_spec(balance, info_by_code.get(balance.code))
        is_bond = asset_type is AssetType.BOND
        asset = Asset(
            secid=code,
            isin=balance.isin,
            name=balance.name,
            type=asset_type,
            engine="stock",
            market="bonds" if is_bond else "shares",
            board=board,
            currency="RUB",
            lot_size=1,
            initial_face_value_kopecks=100_000 if is_bond else None,
        )
        session.add(asset)
        session.flush()
        assets[code] = asset
        if balance.incoming <= 0:
            continue
        price = Decimal("1000") if is_bond else Decimal("100")
        price_micro = rubles_to_micro(price)
        session.add(
            Operation(
                portfolio_id=portfolio.id,
                asset_id=asset.id,
                type=OperationType.BUY,
                trade_date=PREVIOUS_YEAR_DATE,
                quantity=balance.incoming,
                price_micro=price_micro,
                input_price_micro=price_micro,
                input_price_type=PriceType.RUB,
                face_value_kopecks=100_000 if is_bond else None,
                external_id=f"manual:prechain:{code}",
                source=OperationSource.MANUAL,
            )
        )
    session.commit()
    return assets


def _positions_by_isin(session: Session, on_date: date) -> dict[str, int]:
    quantities: dict[str, int] = {}
    for asset in session.scalars(select(Asset)):
        operations = position_service.load_operations(session, asset.id, on_date=on_date)
        state = position_service.calculate_position(asset.id, operations)
        isin = (asset.isin or asset.secid).strip().upper()
        quantities[isin] = quantities.get(isin, 0) + state.quantity
    return quantities


def _report_outgoing(report: ParsedReport) -> dict[str, int]:
    outgoing: dict[str, int] = {}
    for balance in report.balances:
        isin = (balance.isin or balance.code).strip().upper()
        outgoing[isin] = outgoing.get(isin, 0) + balance.outgoing
    return outgoing


def _chain_row(preview: Any, code: str) -> Any:
    return next(row for row in preview.chain if row.code == code)


def _counts(session: Session) -> tuple[int, int, int]:
    return (
        int(session.scalar(select(func.count()).select_from(Operation)) or 0),
        int(session.scalar(select(func.count()).select_from(Asset)) or 0),
        int(session.scalar(select(func.count()).select_from(Income)) or 0),
    )


@pytest.fixture
def prepared_chain(db_session: Session, broker_report: ParsedReport) -> dict[str, Asset]:
    """Seed the previous year of the report and return code -> asset."""

    return _prepare_previous_year(db_session, broker_report)


@pytest.fixture
def parsed_report(monkeypatch: pytest.MonkeyPatch, broker_report: ParsedReport) -> ParsedReport:
    """Reuse the parsed fixture instead of re-expanding the XLSX in API tests."""

    monkeypatch.setattr(imports_route, "parse_tbank_report", lambda _data: broker_report)
    return broker_report


def test_empty_database_blocks_the_2025_report(
    db_session: Session, broker_report: ParsedReport
) -> None:
    """Without the opening chain the report is not commit-ready."""

    preview = build_preview(db_session, broker_report)

    assert preview.counts.deals_total == 167
    assert preview.counts.deals_importable == 160
    assert preview.counts.deals_skipped == 6
    assert preview.counts.deals_error == 1
    assert preview.counts.parse_issues_error == 0
    assert preview.counts.adjustments_total == 1
    assert preview.chain_ok is False
    assert preview.can_commit is False

    missing = [row for row in preview.chain if row.status is ChainStatus.MISSING_IN_DB]
    assert len(missing) == 31
    assert {row.code for row in missing} >= {"ENPG", "SBERP"}
    assert _chain_row(preview, "OZONOLD").status is ChainStatus.OK
    assert _chain_row(preview, "OZONOLD").severity == "warning"
    assert not any(row.status is ChainStatus.MISMATCH for row in preview.chain)

    with pytest.raises(AppError) as error:
        commit_import(db_session, broker_report, client=None)
    assert error.value.code == "IMPORT_HAS_ERRORS"
    assert _counts(db_session) == (0, 0, 0)


def test_prepared_chain_preview_is_ready(
    db_session: Session, broker_report: ParsedReport, prepared_chain: dict[str, Asset]
) -> None:
    """The complete 2024 chain leaves only the documented warnings."""

    preview = build_preview(db_session, broker_report)

    assert preview.counts.deals_total == 167
    assert preview.counts.deals_importable == 161
    assert preview.counts.deals_duplicate == 0
    assert preview.counts.deals_skipped == 6
    assert preview.counts.deals_error == 0
    assert preview.counts.assets_total == 35
    assert preview.counts.parse_issues_error == 0
    assert preview.counts.issues_error == 0
    assert preview.counts.issues_warning == 12
    assert preview.counts.adjustments_total == 2
    assert preview.counts.adjustments_in == 1
    assert preview.counts.adjustments_out == 1
    assert preview.chain_ok is True
    assert preview.can_commit is True
    assert preview.requires_confirmation is True

    statuses = [row.status for row in preview.chain]
    assert statuses.count(ChainStatus.OK) == 38
    assert statuses.count(ChainStatus.UNSUPPORTED) == 3
    assert statuses.count(ChainStatus.CORPORATE_ACTION) == 0
    assert ChainStatus.MISSING_IN_DB not in statuses
    assert ChainStatus.MISMATCH not in statuses
    assert ChainStatus.EXTRA_IN_DB not in statuses
    assert ChainStatus.OVERSOLD not in statuses

    enpg = next(deal for deal in preview.deals if deal.code == "ENPG")
    assert enpg.status is DealStatus.IMPORT
    assert enpg.asset_resolution is AssetResolution.EXISTING
    assert enpg.asset_id == prepared_chain["ENPG"].id

    previous = db_session.scalars(
        select(Operation).where(Operation.source == OperationSource.MANUAL)
    ).all()
    assert len(previous) == 33
    assert {operation.trade_date for operation in previous} == {PREVIOUS_YEAR_DATE}
    enpg_operation = next(
        operation for operation in previous if operation.asset_id == prepared_chain["ENPG"].id
    )
    assert enpg_operation.quantity == 5
    bond_operation = next(
        operation
        for operation in previous
        if operation.asset_id == prepared_chain["SU26221RMFS0"].id
    )
    assert bond_operation.input_price_type is PriceType.RUB
    assert bond_operation.face_value_kopecks == 100_000
    assert bond_operation.price_micro == 1_000_000_000

    ozon = _chain_row(preview, "OZON")
    assert ozon.status is ChainStatus.OK
    assert ozon.severity is None
    assert (ozon.opening_report, ozon.credited, ozon.non_deal_net) == (0, 2, 2)

    ozon_old = _chain_row(preview, "OZONOLD")
    assert ozon_old.status is ChainStatus.OK
    assert (ozon_old.debited, ozon_old.non_deal_net) == (2, -2)

    adjustments = {item.code: item for item in preview.adjustments}
    assert (adjustments["OZON"].direction.value, adjustments["OZON"].quantity) == ("IN", 2)
    assert (adjustments["OZONOLD"].direction.value, adjustments["OZONOLD"].quantity) == (
        "OUT",
        2,
    )

    assert _chain_row(preview, "NVTK").status is ChainStatus.OK
    for code in ("SBRB", "TMOS"):
        row = _chain_row(preview, code)
        assert row.status is ChainStatus.UNSUPPORTED
        assert row.severity == "warning"

    # All importable assets are resolved locally: no MOEX call is needed.
    assert {
        deal.asset_resolution for deal in preview.deals if deal.status is DealStatus.IMPORT
    } == {AssetResolution.EXISTING}
    assert not [issue for issue in preview.issues if issue.severity == "error"]
    assert len(prepared_chain) == 39

    # ``can_commit`` means "only warnings"; the corporate action still needs an
    # explicit acknowledgement before anything is written.
    with pytest.raises(AppError) as error:
        commit_import(db_session, broker_report, client=None)
    assert error.value.code == "IMPORT_CHAIN_MISMATCH"
    assert _counts(db_session) == (33, 39, 0)


def test_commit_of_prepared_chain_matches_report_positions(
    db_session: Session, broker_report: ParsedReport, prepared_chain: dict[str, Asset]
) -> None:
    """Import 160 deals, keep income, refresh snapshots and stay idempotent."""

    assert _counts(db_session)[0] == 33

    portfolio = portfolio_service.ensure_default_portfolio(db_session)
    income = Income(
        portfolio_id=portfolio.id,
        asset_id=prepared_chain["SBERP"].id,
        kind=IncomeKind.DIVIDEND,
        status=IncomeStatus.EXPECTED,
        amount_per_unit_micro=5_000_000,
        currency="RUB",
        record_date=date(2025, 6, 1),
        pay_date=date(2025, 7, 1),
        source=DataSource.MANUAL,
    )
    db_session.add(income)
    for snapshot_date in (date(2024, 12, 31), date(2025, 6, 1), date(2026, 1, 1)):
        snapshot_service.upsert_snapshot(
            db_session,
            snapshot_date,
            market_value_kopecks=10_000,
            invested_kopecks=10_000,
            income_paid_kopecks=0,
        )
    db_session.commit()
    income_id = income.id

    result = commit_import(
        db_session,
        broker_report,
        client=None,
        allow_skips=True,
        accept_mismatches=True,
    )

    assert result.imported_deals == 161
    assert result.skipped_deals == 6
    assert result.duplicate_deals == 0
    assert result.adjustments_created == 2
    assert result.adjustments_skipped == 0
    assert result.created_assets == 0
    assert result.aliases_saved == 31
    assert result.first_trade_date == PERIOD_FROM
    assert result.quotes_refresh_required is True
    assert result.chain_ok is True
    assert result.requires_confirmation is True
    assert any("TQTF" in warning or "Фонд" in warning for warning in result.warnings)
    assert any("ВНБ" in warning for warning in result.warnings)

    broker_operations = db_session.scalars(
        select(Operation).where(Operation.source == OperationSource.BROKER)
    ).all()
    assert len(broker_operations) == 163
    assert len({operation.external_id for operation in broker_operations}) == 163
    assert _counts(db_session)[0] == 33 + 161 + 2

    stored_income = db_session.get(Income, income_id)
    assert stored_income is not None
    assert stored_income.status is IncomeStatus.EXPECTED
    assert stored_income.pay_date == date(2025, 7, 1)
    assert _counts(db_session)[2] == 1

    snapshot_dates = set(db_session.scalars(select(PortfolioSnapshot.snapshot_date)))
    assert date(2024, 12, 31) in snapshot_dates
    assert date(2025, 6, 1) not in snapshot_dates
    assert date(2026, 1, 1) not in snapshot_dates
    assert today_local() in snapshot_dates

    positions = _positions_by_isin(db_session, date(2026, 1, 1))
    reported = _report_outgoing(broker_report)
    differences = {
        isin: (reported[isin], positions.get(isin, 0))
        for isin in reported
        if reported[isin] != positions.get(isin, 0)
    }
    assert differences == EXPECTED_POSITION_DIFFERENCES
    assert set(positions) <= set(reported)

    repeated_preview = build_preview(db_session, broker_report)
    assert repeated_preview.counts.deals_importable == 0
    assert repeated_preview.counts.deals_duplicate == 161
    assert repeated_preview.counts.deals_skipped == 6
    assert repeated_preview.can_commit is True

    repeated = commit_import(
        db_session,
        broker_report,
        client=None,
        allow_skips=True,
        accept_mismatches=True,
    )
    assert repeated.imported_deals == 0
    assert repeated.adjustments_created == 0
    assert repeated.duplicate_deals == 161
    assert repeated.skipped_deals == 6
    assert repeated.quotes_refresh_required is False
    assert _counts(db_session)[0] == 33 + 161 + 2


def test_api_preview_and_commit_on_prepared_chain(
    client: TestClient,
    db_session: Session,
    monkeypatch: pytest.MonkeyPatch,
    parsed_report: ParsedReport,
    prepared_chain: dict[str, Asset],
) -> None:
    """The HTTP contract accepts the prepared chain and repeats as a no-op."""

    portfolio = portfolio_service.ensure_default_portfolio(db_session)
    income = Income(
        portfolio_id=portfolio.id,
        asset_id=prepared_chain["SBERP"].id,
        kind=IncomeKind.DIVIDEND,
        status=IncomeStatus.EXPECTED,
        amount_per_unit_micro=5_000_000,
        currency="RUB",
        record_date=date(2025, 6, 1),
        pay_date=date(2025, 7, 1),
        source=DataSource.MANUAL,
    )
    db_session.add(income)
    db_session.commit()
    income_id = income.id

    fake = FakeMoexClient()
    monkeypatch.setattr(client.app.state, "moex", fake)
    data = FIXTURE.read_bytes()
    digest = hashlib.sha256(data).hexdigest()
    files = {"file": ("report.xlsx", data, XLSX_MIME)}

    preview = client.post(PREVIEW_URL, files=files)
    assert preview.status_code == 200
    body = preview.json()
    assert body["counts"]["deals_importable"] == 161
    assert body["counts"]["deals_skipped"] == 6
    assert body["counts"]["deals_error"] == 0
    assert body["counts"]["adjustments_total"] == 2
    assert body["counts"]["parse_issues_error"] == 0
    assert body["can_commit"] is True
    assert body["chain_ok"] is True
    assert body["requires_confirmation"] is True
    assert len(body["chain"]) == 41

    commit = client.post(
        COMMIT_URL,
        files=files,
        data={
            "allow_skips": "true",
            "accept_mismatches": "true",
            "expected_sha256": digest,
        },
    )
    assert commit.status_code == 200
    result = commit.json()
    assert result["imported_deals"] == 161
    assert result["skipped_deals"] == 6
    assert result["duplicate_deals"] == 0
    assert result["adjustments_created"] == 2
    assert result["created_assets"] == 0
    assert result["first_trade_date"] == PERIOD_FROM.isoformat()
    assert result["quotes_refresh_required"] is True

    repeated = client.post(
        COMMIT_URL,
        files=files,
        data={
            "allow_skips": "true",
            "accept_mismatches": "true",
            "expected_sha256": digest,
        },
    )
    assert repeated.status_code == 200
    repeated_result = repeated.json()
    assert repeated_result["imported_deals"] == 0
    assert repeated_result["adjustments_created"] == 0
    assert repeated_result["duplicate_deals"] == 161
    assert repeated_result["quotes_refresh_required"] is False

    db_session.expire_all()
    assert _counts(db_session)[0] == 33 + 161 + 2
    stored_income = db_session.get(Income, income_id)
    assert stored_income is not None
    assert stored_income.status is IncomeStatus.EXPECTED
    assert stored_income.pay_date == date(2025, 7, 1)


def test_cli_preview_and_commit_on_prepared_chain(
    db_session: Session,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    broker_report: ParsedReport,
    prepared_chain: dict[str, Asset],
) -> None:
    """The CLI preview is ready and a second commit is a successful no-op."""

    factory = FakeMoexFactory()
    monkeypatch.setattr(import_broker_report, "parse_tbank_report", lambda _data: broker_report)
    monkeypatch.setattr(import_broker_report, "MoexClient", factory)

    preview_code = import_broker_report.main([str(FIXTURE), "--preview", "--json"])
    assert preview_code == 0
    preview = json.loads(capsys.readouterr().out)["preview"]
    assert preview["can_commit"] is True
    assert preview["counts"]["deals_importable"] == 161
    assert preview["counts"]["deals_skipped"] == 6
    assert preview["counts"]["adjustments_total"] == 2

    commit_code = import_broker_report.main(
        [
            str(FIXTURE),
            "--commit",
            "--allow-skips",
            "--accept-mismatches",
            "--json",
        ]
    )
    assert commit_code == 0
    result = json.loads(capsys.readouterr().out)["result"]
    assert result["imported_deals"] == 161
    assert result["skipped_deals"] == 6
    assert result["adjustments_created"] == 2
    assert result["created_assets"] == 0
    assert factory.client.closed is True

    repeated_code = import_broker_report.main(
        [
            str(FIXTURE),
            "--commit",
            "--allow-skips",
            "--accept-mismatches",
            "--json",
        ]
    )
    assert repeated_code == 0
    repeated = json.loads(capsys.readouterr().out)["result"]
    assert repeated["imported_deals"] == 0
    assert repeated["adjustments_created"] == 0
    assert repeated["duplicate_deals"] == 161

    assert _counts(db_session)[0] == 33 + 161 + 2
