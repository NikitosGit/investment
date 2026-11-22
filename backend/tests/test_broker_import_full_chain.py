"""Full 2022-2026 broker chain over the local real reports (skipped if absent).

The test never calls the network: a deterministic MOEX fake resolves every code
from the report's 4.1 metadata. Closed/delisted handling with real ``MoexNotFound``
is covered separately in ``test_broker_import_commit.py``.
"""

from datetime import date
from pathlib import Path

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.enums import AssetType
from app.db.models.income import Income
from app.providers.broker import ParsedReport, parse_tbank_report
from app.providers.moex.errors import MoexNotFound, MoexParseError
from app.providers.moex.schemas import Bondization, SecurityInfo
from app.services import position_service
from app.services.broker_import_resolver import is_fund
from app.services.broker_import_service import build_preview, commit_import

REPORTS_DIR = Path(__file__).resolve().parents[2] / "broker reports"
pytestmark = pytest.mark.skipif(
    not REPORTS_DIR.is_dir(),
    reason="local broker reports are not available",
)


class ReportMoexClient:
    """Resolve every report code from 4.1 metadata instead of the network."""

    def __init__(self, reports: list[ParsedReport]) -> None:
        self._info_by_code: dict[str, object] = {}
        self._info_by_isin: dict[str, object] = {}
        for report in reports:
            for item in report.assets:
                self._info_by_code.setdefault(item.code.strip().upper(), item)
                if item.isin:
                    self._info_by_isin.setdefault(item.isin.strip().upper(), item)

    def get_security_info(self, secid: str, board: str | None = None) -> SecurityInfo:
        code = secid.strip().upper()
        info = self._info_by_code.get(code)
        if info is None:
            return SecurityInfo(
                secid=code,
                name=code,
                short_name=code,
                isin=None,
                type=AssetType.STOCK,
                board=board or "TQBR",
                currency="RUB",
                lot_size=1,
                raw={"TYPE": "stock"},
            )
        type_text = (getattr(info, "type_text", "") or "").casefold()
        is_bond = (
            (board or "").startswith(("TQCB", "TQOB"))
            or "облигац" in type_text
            or "офз" in type_text
        )
        isin = getattr(info, "isin", None)
        return SecurityInfo(
            secid=code,
            name=getattr(info, "name", code),
            short_name=code,
            isin=isin,
            type=AssetType.BOND if is_bond else AssetType.STOCK,
            board=board or ("TQCB" if is_bond else "TQBR"),
            currency="RUB",
            lot_size=1,
            face_value_kopecks=100_000 if is_bond else None,
            raw={"TYPE": "bond" if is_bond else "stock"},
        )

    def get_bondization(self, _secid: str) -> Bondization:
        return Bondization(coupons=[], amortizations=[])

    def close(self) -> None:
        pass


class ErroringReportMoexClient(ReportMoexClient):
    """Real-MOEX failure shape: old closed codes and parse errors."""

    NOT_FOUND = frozenset(("US5603172082", "OZONOLD", "NBIS", "NL0009805522"))
    PARSE_ERROR = frozenset(("ENPG", "RU000A108L81"))

    def get_security_info(self, secid: str, board: str | None = None) -> SecurityInfo:
        code = secid.strip().upper()
        if code in self.NOT_FOUND:
            raise MoexNotFound()
        if code in self.PARSE_ERROR:
            raise MoexParseError()
        return super().get_security_info(secid, board)


def _fund_isins(report: ParsedReport) -> set[str]:
    info_by_code = {item.code.strip().upper(): item for item in report.assets}
    info_by_isin = {item.isin.strip().upper(): item for item in report.assets if item.isin}
    result: set[str] = set()
    for balance in report.balances:
        code = balance.code.strip().upper()
        isin = (balance.isin or "").strip().upper()
        info = info_by_code.get(code) or info_by_isin.get(isin)
        fund = is_fund(
            code,
            isin,
            balance.name,
            getattr(info, "name", None) if info else None,
            getattr(info, "type_text", None) if info else None,
        )
        if fund and isin:
            result.add(isin)
    return result


def _positions_by_isin(session: Session, on_date: date) -> dict[str, int]:
    from app.db.models.asset import Asset

    quantities: dict[str, int] = {}
    for asset in session.scalars(select(Asset)):
        operations = position_service.load_operations(session, asset.id, on_date=on_date)
        state = position_service.calculate_position(asset.id, operations)
        isin = (asset.isin or asset.secid).strip().upper()
        quantities[isin] = quantities.get(isin, 0) + state.quantity
    return quantities


def test_full_chain_2022_2026_matches_31_quantities(db_session: Session) -> None:
    paths = sorted(REPORTS_DIR.glob("broker-report-*.xlsx"))
    assert len(paths) == 5
    reports = [parse_tbank_report(path) for path in paths]
    client = ReportMoexClient(reports)

    for report in reports:
        preview = build_preview(db_session, report)
        assert preview.can_commit is True, (report.period_from, preview.issues)
        result = commit_import(
            db_session,
            report,
            client=client,
            accept_mismatches=True,
        )
        assert result.imported_deals >= 0

        positions = _positions_by_isin(db_session, report.period_to)
        fund_isins = _fund_isins(report)
        report_outgoing: dict[str, int] = {}
        for balance in report.balances:
            isin = (balance.isin or balance.code).strip().upper()
            report_outgoing[isin] = report_outgoing.get(isin, 0) + balance.outgoing
        for isin, outgoing in report_outgoing.items():
            if isin in fund_isins:
                continue
            assert positions.get(isin, 0) == outgoing, (report.period_to, isin)
        assert (db_session.scalar(select(func.count()).select_from(Income)) or 0) == 0

    repeated_preview = build_preview(db_session, reports[-1])
    assert repeated_preview.chain_ok is True
    assert repeated_preview.can_commit is True
    assert all(row.status.value != "MISSING_IN_DB" for row in repeated_preview.chain)

    repeated = commit_import(
        db_session,
        reports[-1],
        client=client,
        accept_mismatches=True,
    )
    assert repeated.imported_deals == 0
    assert repeated.adjustments_created == 0


def test_full_chain_with_real_moex_error_shapes(db_session: Session) -> None:
    paths = sorted(REPORTS_DIR.glob("broker-report-*.xlsx"))
    assert len(paths) == 5
    reports = [parse_tbank_report(path) for path in paths]
    client = ErroringReportMoexClient(reports)
    warnings: list[str] = []

    for report in reports:
        result = commit_import(
            db_session,
            report,
            client=client,
            allow_skips=True,
            accept_mismatches=True,
        )
        warnings.extend(result.warnings)
        assert (db_session.scalar(select(func.count()).select_from(Income)) or 0) == 0

    assert warnings

    final_positions = _positions_by_isin(db_session, reports[-1].period_to)
    fund_isins = _fund_isins(reports[-1])
    final_outgoing: dict[str, int] = {}
    for balance in reports[-1].balances:
        isin = (balance.isin or balance.code).strip().upper()
        final_outgoing[isin] = final_outgoing.get(isin, 0) + balance.outgoing
    for isin, outgoing in final_outgoing.items():
        if isin in fund_isins:
            continue
        assert final_positions.get(isin, 0) == outgoing, isin
    assert final_positions.get("US5603172082", 0) == 0
    assert final_positions.get("OZONOLD", 0) == 0

    closed_preview = build_preview(db_session, reports[-1])
    # The parse-error position RU000A108L81 remains visible as an unresolved
    # opening, but the other year-end quantities still match 3.1.
    assert all(
        row.status.value != "MISSING_IN_DB"
        for row in closed_preview.chain
        if row.code != "RU000A108L81"
    )

    repeated = commit_import(
        db_session,
        reports[-1],
        client=client,
        allow_skips=True,
        accept_mismatches=True,
    )
    assert repeated.imported_deals == 0
    assert repeated.adjustments_created == 0
