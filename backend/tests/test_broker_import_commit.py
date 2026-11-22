"""Commit tests for the broker import service (stage 2c).

Synthetic reports cover strict abort, skipped errors, accepted chain
mismatches, oversells, idempotency, manual mapping, MOEX creation, percent
bonds, rollback, snapshots and income isolation. Everything runs against the
temporary SQLite database from ``conftest``; MOEX is a fake client and the
network is never used.
"""

from datetime import date, time
from decimal import Decimal

import pytest
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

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
from app.db.models.bond import BondAmortization
from app.db.models.broker_alias import BrokerAssetAlias
from app.db.models.income import Income
from app.db.models.operation import Operation
from app.db.models.snapshot import PortfolioSnapshot
from app.providers.broker import (
    CommissionKind,
    IssueCode,
    ParsedAssetInfo,
    ParsedBalance,
    ParsedCommission,
    ParsedDeal,
    ParsedIssue,
    ParsedReport,
    Section,
)
from app.providers.moex.errors import MoexNotFound
from app.providers.moex.schemas import (
    AmortizationInfo,
    Bondization,
    CouponInfo,
    SecurityInfo,
)
from app.services import (
    asset_service,
    operation_service,
    portfolio_service,
    position_service,
    snapshot_service,
)
from app.services.broker_import_models import alias_code
from app.services.broker_import_service import (
    AssetResolution,
    ChainStatus,
    DealStatus,
    PreviewIssueCode,
    build_preview,
    commit_import,
)

PERIOD_FROM = date(2025, 1, 1)
PERIOD_TO = date(2025, 12, 31)
TRADE_DATE = date(2025, 3, 10)


def _bond_schedule() -> Bondization:
    return Bondization(
        coupons=[
            CouponInfo(
                pay_date=date(2030, 1, 1),
                record_date=date(2029, 12, 20),
                amount_per_unit_micro=1_500_000,
            )
        ],
        amortizations=[
            AmortizationInfo(
                amortization_date=date(2024, 1, 15),
                amount_per_unit_kopecks=10_000,
            )
        ],
    )


class FakeMoexClient:
    """Minimal MOEX client returning deterministic metadata."""

    def __init__(
        self,
        *,
        fail_secid: str | None = None,
        fail_bondization: str | None = None,
        not_found: set[str] | None = None,
        bondization: Bondization | None = None,
    ) -> None:
        self.fail_secid = fail_secid
        self.not_found = not_found or set()
        self.fail_bondization = fail_bondization
        self.bondization = bondization or Bondization(coupons=[], amortizations=[])
        self.security_calls: list[str] = []
        self.bondization_calls: list[str] = []

    def get_security_info(self, secid: str, board: str | None = None) -> SecurityInfo:
        self.security_calls.append(secid)
        if secid in self.not_found:
            raise MoexNotFound()
        if self.fail_secid is not None and secid == self.fail_secid:
            raise RuntimeError(
                f"transport reset while calling http://internal-moex/{secid} for {secid}"
            )
        is_bond = (board or "").startswith("TQCB") or (board or "").startswith("TQOB")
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
        if self.fail_bondization is not None and secid == self.fail_bondization:
            raise RuntimeError(
                f"transport reset while calling http://internal-moex/{secid}/bondization"
            )
        return self.bondization


def _deal(
    *,
    row_number: int = 10,
    trade_number: str = "1",
    side: OperationType = OperationType.BUY,
    code: str = "TEST",
    board: str | None = "TQBR",
    quantity: int = 10,
    price: Decimal = Decimal("100"),
    price_currency: PriceType = PriceType.RUB,
    trade_date: date = TRADE_DATE,
    trade_time: time | None = None,
    venue: str = "ММВБ",
    settlement_type: str = "CLR",
    settlement_currency: str = "RUB",
    note: str | None = None,
    commissions: tuple[ParsedCommission, ...] = (),
) -> ParsedDeal:
    amount = (price * quantity).quantize(Decimal("0.01"))
    return ParsedDeal(
        row_number=row_number,
        trade_number=trade_number,
        order_number=None,
        trade_date=trade_date,
        trade_time=trade_time,
        venue=venue,
        side=side,
        asset_name=f"Актив {code}",
        code=code,
        board=board,
        price=price,
        price_currency=price_currency,
        quantity=quantity,
        amount_no_akd=amount,
        akd=Decimal("0.00"),
        amount_total=amount,
        settlement_type=settlement_type,
        settlement_currency=settlement_currency,
        commissions=list(commissions),
        note=note,
    )


def _balance(
    *,
    row_number: int = 100,
    code: str = "TEST",
    isin: str | None = "RU000TEST0001",
    incoming: int = 0,
    credited: int = 0,
    debited: int = 0,
    outgoing: int | None = None,
) -> ParsedBalance:
    if outgoing is None:
        outgoing = incoming + credited - debited
    return ParsedBalance(
        row_number=row_number,
        name=f"Актив {code}",
        code=code,
        isin=isin,
        incoming=incoming,
        credited=credited,
        debited=debited,
        outgoing=outgoing,
        planned_outgoing=outgoing,
    )


def _report(
    *,
    deals: tuple[ParsedDeal, ...] = (),
    balances: tuple[ParsedBalance, ...] = (),
    assets: tuple[ParsedAssetInfo, ...] = (),
    issues: tuple[ParsedIssue, ...] = (),
    period_from: date = PERIOD_FROM,
    period_to: date = PERIOD_TO,
) -> ParsedReport:
    return ParsedReport(
        broker="Т-Банк",
        period_from=period_from,
        period_to=period_to,
        report_date=None,
        deals=list(deals),
        balances=list(balances),
        assets=list(assets),
        issues=list(issues),
    )


def _asset_info(
    *,
    code: str,
    isin: str,
    type_text: str = "акция обыкновенная",
    name: str | None = None,
) -> ParsedAssetInfo:
    return ParsedAssetInfo(
        row_number=500,
        name=name or f"Актив {code}",
        code=code,
        isin=isin,
        state_reg_code=None,
        type_text=type_text,
        issuer=None,
    )


def _parser_issue(*, row_number: int = 999) -> ParsedIssue:
    return ParsedIssue(
        severity="error",
        code=IssueCode.ROW_INVALID,
        section=Section.DEALS,
        row_number=row_number,
        message=f"Строка {row_number}: не удалось разобрать количество",
        details={"reason": "QUANTITY_INVALID"},
    )


def _add_asset(
    session: Session,
    *,
    secid: str = "TEST",
    isin: str | None = "RU000TEST0001",
    board: str = "TQBR",
    asset_type: AssetType = AssetType.STOCK,
    face_value_kopecks: int | None = None,
) -> Asset:
    asset = Asset(
        secid=secid,
        isin=isin,
        name=secid,
        type=asset_type,
        engine="stock",
        market="shares" if asset_type is AssetType.STOCK else "bonds",
        board=board,
        currency="RUB",
        lot_size=1,
        initial_face_value_kopecks=face_value_kopecks,
    )
    session.add(asset)
    session.commit()
    return asset


def _add_operation(
    session: Session,
    asset: Asset,
    *,
    trade_date: date,
    quantity: int,
) -> Operation:
    portfolio = portfolio_service.ensure_default_portfolio(session, commit=False)
    price_micro = rubles_to_micro(Decimal("100"))
    operation = Operation(
        portfolio_id=portfolio.id,
        asset_id=asset.id,
        type=OperationType.BUY,
        trade_date=trade_date,
        quantity=quantity,
        price_micro=price_micro,
        input_price_micro=price_micro,
        input_price_type=PriceType.RUB,
        source=OperationSource.MANUAL,
    )
    session.add(operation)
    session.commit()
    return operation


def _counts(session: Session) -> tuple[int, int, int, int]:
    return (
        int(session.scalar(select(func.count()).select_from(Operation)) or 0),
        int(session.scalar(select(func.count()).select_from(Asset)) or 0),
        int(session.scalar(select(func.count()).select_from(Income)) or 0),
        int(session.scalar(select(func.count()).select_from(BrokerAssetAlias)) or 0),
    )


def _simple_buy_report(
    *, code: str = "TEST", isin: str | None = "RU000TEST0001", quantity: int = 10
) -> ParsedReport:
    return _report(
        deals=(_deal(trade_number="1", code=code, quantity=quantity),),
        balances=(
            _balance(code=code, isin=isin, incoming=0, credited=quantity, outgoing=quantity),
        ),
    )


# ---------------------------------------------------------------- strict modes


def test_strict_chain_error_aborts_without_writes(db_session: Session) -> None:
    report = _report(
        deals=(_deal(trade_number="1", quantity=10),),
        balances=(_balance(incoming=10, credited=10, outgoing=20),),
    )

    with pytest.raises(AppError) as error:
        commit_import(db_session, report, client=None)

    assert error.value.code == "IMPORT_CHAIN_MISMATCH"
    details = error.value.details["chain"]
    assert details[0]["code"] == "TEST"
    assert details[0]["status"] == ChainStatus.MISSING_IN_DB.value
    assert _counts(db_session) == (0, 0, 0, 0)


def test_parser_error_blocks_strict_commit_without_writes(db_session: Session) -> None:
    _add_asset(db_session)
    before = _counts(db_session)
    report = _report(
        deals=(_deal(trade_number="1", quantity=10),),
        balances=(_balance(incoming=0, credited=10, outgoing=10),),
        issues=(_parser_issue(row_number=999),),
    )
    preview = build_preview(db_session, report)
    assert preview.counts.parse_issues_error == 1
    assert preview.counts.issues_error == 1
    assert preview.can_commit is False

    with pytest.raises(AppError) as error:
        commit_import(db_session, report, client=None)

    assert error.value.code == "IMPORT_HAS_ERRORS"
    assert error.value.status_code == 400
    assert error.value.details["errors"] == [
        {
            "section": "1.1",
            "row_number": 999,
            "code": "ROW_INVALID",
            "message": "Строка 999: не удалось разобрать количество",
        }
    ]
    assert _counts(db_session) == before


def test_chain_only_mismatch_does_not_count_as_parser_error(db_session: Session) -> None:
    _add_asset(db_session)
    report = _report(
        deals=(_deal(trade_number="1", quantity=10),),
        balances=(_balance(incoming=10, credited=10, outgoing=20),),
    )

    preview = build_preview(db_session, report)

    assert preview.counts.parse_issues_error == 0
    assert preview.counts.issues_error > 0
    assert preview.chain_ok is False

    with pytest.raises(AppError) as error:
        commit_import(db_session, report, client=None)

    assert error.value.code == "IMPORT_CHAIN_MISMATCH"


def test_allow_skips_imports_valid_rows_and_counts_parser_errors(
    db_session: Session,
) -> None:
    _add_asset(db_session)
    report = _report(
        deals=(_deal(trade_number="1", quantity=10),),
        balances=(_balance(incoming=0, credited=10, outgoing=10),),
        issues=(_parser_issue(row_number=999),),
    )

    result = commit_import(db_session, report, client=None, allow_skips=True)

    assert result.imported_deals == 1
    assert result.skipped_deals == 1
    assert any("999" in warning for warning in result.warnings)
    assert (
        db_session.scalar(
            select(func.count())
            .select_from(Operation)
            .where(Operation.source == OperationSource.BROKER)
        )
        == 1
    )


def test_repeated_commit_with_parser_errors_is_noop(db_session: Session) -> None:
    _add_asset(db_session)
    first_report = _simple_buy_report()
    first = commit_import(db_session, first_report, client=None)
    assert first.imported_deals == 1

    repeated_report = _report(
        deals=tuple(first_report.deals),
        balances=tuple(first_report.balances),
        issues=(_parser_issue(row_number=999),),
    )
    preview = build_preview(db_session, repeated_report)
    assert preview.counts.deals_importable == 0
    assert preview.counts.deals_duplicate == 1
    assert preview.counts.parse_issues_error == 1
    assert preview.counts.issues_error == 1

    repeated = commit_import(db_session, repeated_report, client=None)

    assert repeated.imported_deals == 0
    assert repeated.duplicate_deals == 1
    assert repeated.quotes_refresh_required is False
    assert (
        db_session.scalar(
            select(func.count())
            .select_from(Operation)
            .where(Operation.source == OperationSource.BROKER)
        )
        == 1
    )


def test_allow_skips_drops_error_deals_and_imports_the_rest(db_session: Session) -> None:
    _add_asset(db_session, secid="OTHER", isin="RU000OTHER001")
    report = _report(
        deals=(
            _deal(
                row_number=10, trade_number="1", code="TEST", side=OperationType.SELL, quantity=5
            ),
            _deal(row_number=11, trade_number="2", code="OTHER", quantity=5),
        ),
        balances=(
            _balance(code="TEST", isin="RU000TEST0001", incoming=5, debited=5, outgoing=0),
            _balance(row_number=101, code="OTHER", isin="RU000OTHER001", credited=5, outgoing=5),
        ),
    )

    preview = build_preview(db_session, report)
    assert preview.counts.deals_importable == 1
    assert preview.counts.deals_error == 1

    result = commit_import(
        db_session,
        report,
        client=None,
        allow_skips=True,
        accept_mismatches=True,
    )

    assert result.imported_deals == preview.counts.deals_importable == 1
    assert result.skipped_deals == 1
    operations = db_session.scalars(select(Operation)).all()
    assert len(operations) == 1
    assert operations[0].asset_id == db_session.scalar(
        select(Asset.id).where(Asset.secid == "OTHER")
    )
    assert result.warnings


def test_duplicate_trade_number_imports_the_valid_row(db_session: Session) -> None:
    """C1 regression: row 10 wins, the ERROR duplicate row 11 never leaks in."""

    _add_asset(db_session)
    report = _report(
        deals=(
            _deal(
                row_number=10,
                trade_number="1",
                quantity=3,
                price=Decimal("100"),
            ),
            _deal(
                row_number=11,
                trade_number="1",
                quantity=7,
                price=Decimal("999"),
            ),
        ),
        balances=(
            _balance(
                row_number=100,
                incoming=0,
                credited=3,
                outgoing=3,
            ),
        ),
    )

    preview = build_preview(db_session, report)
    assert [(deal.row_number, deal.status) for deal in preview.deals] == [
        (10, DealStatus.IMPORT),
        (11, DealStatus.ERROR),
    ]

    result = commit_import(db_session, report, client=None, allow_skips=True)

    assert result.imported_deals == 1
    assert result.skipped_deals == 1
    operation = db_session.scalar(
        select(Operation).where(Operation.source == OperationSource.BROKER)
    )
    assert operation is not None
    assert operation.external_id == "broker:tbank:1"
    assert (operation.quantity, operation.price_micro) == (3, 100_000_000)


def test_accept_mismatches_allows_missing_opening_with_note(db_session: Session) -> None:
    asset = _add_asset(db_session)
    commission = ParsedCommission(
        kind=CommissionKind.BROKER,
        amount=Decimal("1.00"),
        currency="RUB",
    )
    report = _report(
        deals=(
            _deal(
                trade_number="1",
                quantity=10,
                note="Комиссия брокера=1.00 RUB",
                commissions=(commission,),
            ),
        ),
        balances=(_balance(incoming=10, credited=10, outgoing=20),),
    )

    result = commit_import(
        db_session,
        report,
        client=None,
        accept_mismatches=True,
    )

    assert result.imported_deals == 1
    operation = db_session.scalar(select(Operation))
    assert operation is not None
    assert operation.asset_id == asset.id
    assert operation.source is OperationSource.BROKER
    assert operation.external_id == "broker:tbank:1"
    assert operation.note == "Комиссия брокера=1.00 RUB"
    assert "1.00" in (operation.note or "")


def test_internal_exception_text_is_not_leaked(
    db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    _add_asset(db_session)

    def explode(*_args: object, **_kwargs: object) -> None:
        raise IntegrityError(
            "INSERT INTO operation (note) VALUES ('secret')",
            {},
            Exception("connection reset by peer at http://internal:9000"),
        )

    monkeypatch.setattr(operation_service, "normalize_price", explode)

    with pytest.raises(AppError) as error:
        commit_import(db_session, _simple_buy_report(), client=None)

    exposed = f"{error.value.message} {error.value.details}"
    assert error.value.code == "IMPORT_CONFLICT"
    assert error.value.details == {"error_type": "IntegrityError"}
    assert "INSERT" not in exposed
    assert "connection" not in exposed
    assert "http://" not in exposed
    assert "secret" not in exposed


def test_oversold_requires_skips_not_only_accept_mismatches(db_session: Session) -> None:
    test_asset = _add_asset(db_session)
    _add_operation(db_session, test_asset, trade_date=date(2024, 12, 15), quantity=10)
    _add_asset(db_session, secid="OTHER", isin="RU000OTHER001")
    report = _report(
        deals=(
            _deal(
                row_number=10,
                trade_number="1",
                code="TEST",
                side=OperationType.SELL,
                quantity=15,
                trade_time=time(10, 0),
            ),
            _deal(
                row_number=11,
                trade_number="2",
                code="OTHER",
                quantity=5,
                trade_time=time(11, 0),
            ),
        ),
        balances=(
            _balance(incoming=10, debited=15, outgoing=-5),
            _balance(row_number=101, code="OTHER", isin="RU000OTHER001", credited=5, outgoing=5),
        ),
    )

    preview = build_preview(db_session, report)
    assert preview.counts.deals_error == 1
    assert any(row.status is ChainStatus.OVERSOLD for row in preview.chain)

    with pytest.raises(AppError) as error:
        commit_import(db_session, report, client=None, accept_mismatches=True)
    assert error.value.code == "IMPORT_HAS_ERRORS"

    # Skipping the deal-level error is not enough while mismatches are not
    # acknowledged: the dedicated OVERSOLD branch must fire.
    with pytest.raises(AppError) as chain_error:
        commit_import(db_session, report, client=None, allow_skips=True)
    assert chain_error.value.code == "IMPORT_CHAIN_MISMATCH"
    assert chain_error.value.details["chain"][0]["status"] == ChainStatus.OVERSOLD.value
    assert "минус" in chain_error.value.message
    assert (
        db_session.scalar(
            select(func.count())
            .select_from(Operation)
            .where(Operation.source == OperationSource.BROKER)
        )
        == 0
    )

    result = commit_import(
        db_session,
        report,
        client=None,
        allow_skips=True,
        accept_mismatches=True,
    )

    assert result.imported_deals == 1
    operations = db_session.scalars(
        select(Operation).where(Operation.source == OperationSource.BROKER)
    ).all()
    assert len(operations) == 1
    assert operations[0].asset_id == db_session.scalar(
        select(Asset.id).where(Asset.secid == "OTHER")
    )


# ------------------------------------------------------------- idempotency/map


def test_repeated_commit_is_a_noop(db_session: Session) -> None:
    _add_asset(db_session)
    report = _simple_buy_report()

    first = commit_import(db_session, report, client=None)
    assert first.imported_deals == 1
    assert first.aliases_saved == 1
    assert first.first_trade_date == TRADE_DATE

    second = commit_import(db_session, report, client=None)

    assert second.imported_deals == 0
    assert second.duplicate_deals == 1
    assert second.aliases_saved == 0
    assert second.created_assets == 0
    assert second.first_trade_date is None
    assert _counts(db_session) == (1, 1, 0, 1)


def test_long_alias_codes_stay_distinct_and_fit_the_column() -> None:
    first = "X" * 70 + "1"
    second = "X" * 70 + "2"

    assert len(alias_code(first)) == 64
    assert len(alias_code(second)) == 64
    assert alias_code(first) != alias_code(second)
    assert alias_code(first) == alias_code(first)
    assert alias_code(" sber ") == "SBER"


def test_repeated_commit_with_corporate_action_is_noop(db_session: Session) -> None:
    asset = _add_asset(db_session)
    _add_operation(db_session, asset, trade_date=date(2024, 12, 15), quantity=5)
    report = _report(
        deals=(_deal(trade_number="1", quantity=2),),
        balances=(
            _balance(
                incoming=5,
                credited=4,
                outgoing=9,
            ),
        ),
    )

    first = commit_import(db_session, report, client=None, accept_mismatches=True)
    assert first.imported_deals == 1
    assert first.adjustments_created == 1
    assert first.requires_confirmation is False

    second = commit_import(db_session, report, client=None)

    assert second.imported_deals == 0
    assert second.adjustments_created == 0
    assert second.duplicate_deals == 1
    assert second.quotes_refresh_required is False
    assert (
        db_session.scalar(
            select(func.count())
            .select_from(Operation)
            .where(Operation.source == OperationSource.BROKER)
        )
        == 2
    )


def test_split_creates_adjust_in_from_31(db_session: Session) -> None:
    asset = _add_asset(db_session)
    _add_operation(db_session, asset, trade_date=date(2024, 12, 15), quantity=10)
    report = _report(
        balances=(
            _balance(
                incoming=10,
                credited=10,
                outgoing=20,
            ),
        )
    )

    preview = build_preview(db_session, report)
    assert len(preview.adjustments) == 1
    assert (preview.adjustments[0].direction.value, preview.adjustments[0].quantity) == (
        "IN",
        10,
    )

    result = commit_import(db_session, report, client=None)

    assert result.imported_deals == 0
    assert result.adjustments_created == 1
    operation = db_session.scalar(
        select(Operation).where(Operation.source == OperationSource.BROKER)
    )
    assert operation is not None
    assert operation.type is OperationType.ADJUST_IN
    assert operation.quantity == 10
    assert operation.trade_date == PERIOD_FROM
    assert operation.price_micro == 1
    assert operation.note is not None and "3.1" in operation.note

    repeated_preview = build_preview(db_session, report)
    assert repeated_preview.counts.adjustments_total == 1
    assert repeated_preview.counts.adjustments_duplicate == 1
    assert repeated_preview.adjustments[0].status.value == "ALREADY_APPLIED"
    assert repeated_preview.can_commit is True

    repeated = commit_import(db_session, report, client=None)
    assert repeated.imported_deals == 0
    assert repeated.adjustments_created == 0
    assert repeated.quotes_refresh_required is False


def test_split_before_sale_does_not_create_false_oversold(
    db_session: Session,
) -> None:
    asset = _add_asset(db_session)
    _add_operation(db_session, asset, trade_date=date(2024, 12, 15), quantity=10)
    report = _report(
        deals=(
            _deal(
                trade_number="1",
                side=OperationType.SELL,
                quantity=15,
            ),
        ),
        balances=(
            _balance(
                incoming=10,
                credited=10,
                debited=15,
                outgoing=5,
            ),
        ),
    )

    preview = build_preview(db_session, report)
    assert preview.deals[0].status is DealStatus.IMPORT
    adjustment = next(item for item in preview.adjustments if item.code == "TEST")
    assert (adjustment.direction.value, adjustment.quantity) == ("IN", 10)

    result = commit_import(db_session, report, client=None)

    assert result.imported_deals == 1
    assert result.adjustments_created == 1
    state = position_service.validate_operation_sequence(db_session, asset.id)
    assert state.quantity == 5


def test_consolidation_creates_adjust_out_and_keeps_final_quantity(
    db_session: Session,
) -> None:
    asset = _add_asset(db_session)
    _add_operation(db_session, asset, trade_date=date(2024, 12, 15), quantity=100_000)
    report = _report(
        balances=(_balance(incoming=100_000, credited=50, debited=100_000, outgoing=50),),
    )

    preview = build_preview(db_session, report)
    assert len(preview.adjustments) == 1
    adjustment = preview.adjustments[0]
    assert (adjustment.direction.value, adjustment.quantity) == ("OUT", 99_950)

    result = commit_import(db_session, report, client=None)

    assert result.imported_deals == 0
    assert result.adjustments_created == 1
    state = position_service.validate_operation_sequence(db_session, asset.id)
    assert state.quantity == 50
    assert state.cost_kopecks == 1_000_000_000


def test_inconsistent_31_identity_is_not_masked_by_adjustment(
    db_session: Session,
) -> None:
    report = _report(balances=(_balance(incoming=0, credited=50, debited=100_000, outgoing=50),))

    preview = build_preview(db_session, report)

    assert not preview.adjustments
    assert preview.chain_ok is False
    assert any(issue.code == PreviewIssueCode.BALANCE_INCONSISTENT for issue in preview.issues)


def test_adjustment_for_asset_without_deals_creates_asset(db_session: Session) -> None:
    report = _report(
        balances=(
            _balance(
                code="OZON",
                isin="RU000A10CW95",
                incoming=0,
                credited=2,
                outgoing=2,
            ),
        ),
        assets=(_asset_info(code="OZON", isin="RU000A10CW95"),),
    )
    client = FakeMoexClient()

    preview = build_preview(db_session, report)
    assert preview.adjustments[0].asset_resolution is AssetResolution.WILL_CREATE
    assert preview.adjustments[0].status.value == "PLANNED"

    result = commit_import(db_session, report, client=client)

    assert result.imported_deals == 0
    assert result.adjustments_created == 1
    assert result.created_assets == 1
    operation = db_session.scalar(
        select(Operation).where(Operation.source == OperationSource.BROKER)
    )
    assert operation is not None
    assert operation.type is OperationType.ADJUST_IN
    assert operation.quantity == 2
    assert operation.asset_id == db_session.scalar(select(Asset.id).where(Asset.secid == "OZON"))


def test_ydx_spb_venue_is_imported_under_moex_board(db_session: Session) -> None:
    report = _report(
        deals=(
            _deal(
                trade_number="1",
                code="YDEX",
                board="PSSU",
                venue="СПБ",
                settlement_type="PSSU",
                quantity=1,
            ),
        ),
        balances=(
            _balance(
                code="YDEX",
                isin="RU000A107T19",
                incoming=0,
                credited=1,
                outgoing=1,
            ),
        ),
        assets=(_asset_info(code="YDEX", isin="RU000A107T19"),),
    )
    client = FakeMoexClient()

    preview = build_preview(db_session, report)
    deal = preview.deals[0]
    assert deal.status is DealStatus.IMPORT
    assert deal.asset_resolution is AssetResolution.WILL_CREATE
    assert [issue.code for issue in deal.issues] == [PreviewIssueCode.VENUE_MAPPED]

    result = commit_import(db_session, report, client=client)

    assert result.imported_deals == 1
    asset = db_session.scalar(select(Asset).where(Asset.secid == "YDEX"))
    assert asset is not None
    assert asset.board == "TQBR"
    operation = db_session.scalar(
        select(Operation).where(Operation.source == OperationSource.BROKER)
    )
    assert operation is not None
    assert "PSSU" in (operation.note or "")


def test_repo_without_board_or_local_asset_is_created_via_moex(
    db_session: Session,
) -> None:
    report = _report(
        deals=(
            _deal(
                trade_number="DEXY83TLB4KF7T8BPUFZ",
                code="RU000A0DKVS5",
                board=None,
                venue="ВНБ",
                settlement_type="RFP",
                quantity=3,
            ),
        ),
        balances=(
            _balance(
                code="NVTK",
                isin="RU000A0DKVS5",
                incoming=0,
                credited=3,
                outgoing=3,
            ),
        ),
        assets=(_asset_info(code="NVTK", isin="RU000A0DKVS5"),),
    )
    client = FakeMoexClient()

    preview = build_preview(db_session, report)
    deal = preview.deals[0]
    assert deal.status is DealStatus.IMPORT
    assert deal.asset_resolution is AssetResolution.WILL_CREATE
    assert deal.asset_id is None

    result = commit_import(db_session, report, client=client)

    assert result.imported_deals == 1
    assert result.created_assets == 1
    asset = db_session.scalar(select(Asset).where(Asset.secid == "NVTK"))
    assert asset is not None
    assert asset.board == "TQBR"
    operation = db_session.scalar(
        select(Operation).where(Operation.source == OperationSource.BROKER)
    )
    assert operation is not None
    assert operation.asset_id == asset.id
    assert "ВНБ" in (operation.note or "")


def test_closed_foreign_asset_missing_on_moex_is_skipped_without_error(
    db_session: Session,
) -> None:
    code = "US5603172082"
    report = _report(
        deals=(
            _deal(row_number=10, trade_number="1", code=code, quantity=10),
            _deal(
                row_number=11,
                trade_number="2",
                code=code,
                side=OperationType.SELL,
                quantity=10,
            ),
        ),
        balances=(
            _balance(
                code=code,
                isin=code,
                incoming=0,
                credited=10,
                debited=10,
                outgoing=0,
            ),
        ),
        assets=(_asset_info(code=code, isin=code),),
    )
    client = FakeMoexClient(not_found={code})

    preview = build_preview(db_session, report)
    asset = next(item for item in preview.assets if item.code == code)
    assert asset.closed is True
    assert asset.final_quantity == 0
    assert any(
        issue.code == PreviewIssueCode.DELISTED_OR_FOREIGN_CLOSED for issue in preview.issues
    )
    assert preview.can_commit is True

    result = commit_import(db_session, report, client=client)

    assert result.imported_deals == 0
    assert result.skipped_deals == 2
    assert any("DELISTED_OR_FOREIGN_CLOSED" in warning for warning in result.warnings)
    assert not db_session.scalars(select(Operation)).all()


def test_unknown_final_quantity_is_not_auto_skipped(db_session: Session) -> None:
    code = "US5603172082"
    report = _report(
        deals=(_deal(trade_number="1", code=code, quantity=10),),
        assets=(_asset_info(code=code, isin=code),),
    )

    with pytest.raises(AppError) as error:
        commit_import(db_session, report, client=FakeMoexClient(not_found={code}))
    assert error.value.code == "IMPORT_ASSET_UNRESOLVED"

    result = commit_import(
        db_session,
        report,
        client=FakeMoexClient(not_found={code}),
        allow_skips=True,
    )
    assert result.imported_deals == 0
    assert result.skipped_deals == 1
    assert result.warnings


def test_open_foreign_asset_missing_on_moex_is_strict_error_and_skippable(
    db_session: Session,
) -> None:
    code = "US5603172082"
    report = _report(
        deals=(_deal(trade_number="1", code=code, quantity=10),),
        balances=(
            _balance(
                code=code,
                isin=code,
                incoming=0,
                credited=10,
                outgoing=10,
            ),
        ),
        assets=(_asset_info(code=code, isin=code),),
    )

    with pytest.raises(AppError) as error:
        commit_import(db_session, report, client=FakeMoexClient(not_found={code}))
    assert error.value.code == "IMPORT_ASSET_UNRESOLVED"

    result = commit_import(
        db_session,
        report,
        client=FakeMoexClient(not_found={code}),
        allow_skips=True,
    )
    assert result.imported_deals == 0
    assert result.skipped_deals == 1
    assert result.warnings


def test_closed_isin_without_db_history_is_ok_warning_not_missing(
    db_session: Session,
) -> None:
    code = "US5603172082"
    report = _report(
        balances=(
            _balance(
                code=code,
                isin=code,
                incoming=10,
                debited=10,
                outgoing=0,
            ),
        ),
        assets=(_asset_info(code=code, isin=code),),
    )

    preview = build_preview(db_session, report)

    assert preview.chain[0].status is ChainStatus.OK
    assert preview.chain[0].severity == "warning"
    assert not preview.adjustments


def test_late_deals_are_excluded_from_repeated_opening_check(
    db_session: Session,
) -> None:
    _add_asset(db_session)
    report = _report(
        period_from=date(2026, 1, 1),
        period_to=date(2026, 10, 31),
        deals=(
            _deal(
                trade_number="1",
                quantity=10,
                trade_date=date(2025, 12, 30),
            ),
        ),
        balances=(
            _balance(
                incoming=0,
                credited=10,
                outgoing=10,
            ),
        ),
    )

    first = commit_import(db_session, report, client=None)
    assert first.imported_deals == 1

    repeated = build_preview(db_session, report)

    assert repeated.counts.deals_duplicate == 1
    assert repeated.chain_ok is True
    assert all(row.status is not ChainStatus.MISSING_IN_DB for row in repeated.chain)
    assert repeated.can_commit is True

    second = commit_import(db_session, report, client=None)
    assert second.imported_deals == 0
    assert second.duplicate_deals == 1


def test_fund_deal_is_skipped_without_adjustment(db_session: Session) -> None:
    report = _report(
        deals=(
            _deal(
                trade_number="1",
                code="LQDT",
                board="TQTF",
                quantity=10,
                price=Decimal("10"),
            ),
        ),
        balances=(
            _balance(
                code="LQDT",
                isin="RU000A100P44",
                incoming=0,
                credited=10,
                outgoing=10,
            ),
        ),
        assets=(
            _asset_info(
                code="LQDT",
                isin="RU000A100P44",
                type_text="пай инвестиционный",
                name="ЛДВТ ETF",
            ),
        ),
    )

    preview = build_preview(db_session, report)

    assert preview.deals[0].status is DealStatus.SKIPPED
    assert not preview.adjustments
    assert preview.counts.adjustments_total == 0


def test_opening_mismatch_does_not_create_adjustment(db_session: Session) -> None:
    report = _report(
        balances=(
            _balance(
                incoming=10,
                credited=0,
                outgoing=10,
            ),
        )
    )

    preview = build_preview(db_session, report)

    assert not preview.adjustments
    assert preview.counts.adjustments_total == 0


def test_unresolved_adjustment_is_warned_and_skippable(db_session: Session) -> None:
    report = _report(
        balances=(
            _balance(
                code="MYST",
                isin="RU000MYST001",
                incoming=0,
                credited=5,
                outgoing=5,
            ),
        )
    )

    preview = build_preview(db_session, report)
    adjustment = preview.adjustments[0]
    assert adjustment.status.value == "UNRESOLVED"
    assert preview.counts.adjustments_error == 1
    assert preview.chain[0].status is ChainStatus.ADJUSTMENT_UNRESOLVED
    assert preview.chain[0].severity == "warning"
    assert preview.can_commit is False

    with pytest.raises(AppError) as error:
        commit_import(db_session, report, client=None)
    assert error.value.code == "IMPORT_HAS_ERRORS"

    result = commit_import(db_session, report, client=None, allow_skips=True)

    assert result.imported_deals == 0
    assert result.adjustments_created == 0
    assert result.adjustments_skipped == 1
    assert any("MYST" in warning for warning in result.warnings)
    assert result.quotes_refresh_required is False


def test_oversold_adjustment_out_is_error_and_skippable(db_session: Session) -> None:
    test_asset = _add_asset(db_session)
    _add_operation(db_session, test_asset, trade_date=date(2024, 12, 15), quantity=10)
    _add_asset(db_session, secid="OTHER", isin="RU000OTHER001")
    report = _report(
        deals=(_deal(row_number=10, trade_number="1", code="OTHER", quantity=1),),
        balances=(
            _balance(row_number=100, incoming=10, debited=20, outgoing=-10),
            _balance(
                row_number=101,
                code="OTHER",
                isin="RU000OTHER001",
                incoming=0,
                credited=1,
                outgoing=1,
            ),
        ),
    )

    preview = build_preview(db_session, report)
    adjustment = preview.adjustments[0]
    assert adjustment.direction.value == "OUT"
    assert adjustment.quantity == 20
    assert adjustment.status.value == "ERROR"
    assert preview.can_commit is False

    result = commit_import(
        db_session,
        report,
        client=None,
        allow_skips=True,
        accept_mismatches=True,
    )

    assert result.imported_deals == 1
    assert result.adjustments_created == 0
    assert result.adjustments_skipped == 1
    assert (
        db_session.scalar(
            select(func.count())
            .select_from(Operation)
            .where(Operation.type.in_((OperationType.ADJUST_IN, OperationType.ADJUST_OUT)))
        )
        == 0
    )


def test_asset_map_resolves_unresolved_code_and_saves_alias(db_session: Session) -> None:
    asset = _add_asset(db_session, secid="SBER", isin="RU0009029540")
    unknown_isin = "XX0000000001"
    report = _report(
        deals=(_deal(trade_number="1", code=unknown_isin, quantity=10),),
        balances=(_balance(code=unknown_isin, isin=None, incoming=0, credited=10, outgoing=10),),
    )

    before = build_preview(db_session, report)
    assert before.deals[0].status is DealStatus.ERROR
    assert before.deals[0].asset_resolution is AssetResolution.UNRESOLVED

    mapped = build_preview(db_session, report, asset_map={unknown_isin.lower(): asset.id})
    assert mapped.deals[0].asset_resolution is AssetResolution.EXISTING
    assert mapped.deals[0].asset_id == asset.id

    result = commit_import(
        db_session,
        report,
        client=None,
        asset_map={unknown_isin: asset.id},
        accept_mismatches=True,
    )

    assert result.imported_deals == 1
    alias = db_session.scalar(select(BrokerAssetAlias))
    assert alias is not None
    assert (alias.broker, alias.code, alias.asset_id) == ("tbank", unknown_isin, asset.id)

    after = build_preview(db_session, report)
    assert after.deals[0].asset_resolution is AssetResolution.ALIAS
    assert after.deals[0].asset_id == asset.id


def test_manual_mapping_overrides_existing_alias(db_session: Session) -> None:
    old_asset = _add_asset(db_session, secid="SBER", isin="RU0009029540")
    new_asset = _add_asset(db_session, secid="GAZP", isin="RU0007661625")
    db_session.add(BrokerAssetAlias(broker="tbank", code="TEST", asset_id=old_asset.id))
    db_session.commit()
    report = _simple_buy_report()

    result = commit_import(
        db_session,
        report,
        client=None,
        asset_map={"TEST": new_asset.id},
    )

    assert result.imported_deals == 1
    operation = db_session.scalar(select(Operation))
    assert operation is not None
    assert operation.asset_id == new_asset.id
    alias = db_session.scalar(select(BrokerAssetAlias))
    assert alias is not None
    assert alias.asset_id == new_asset.id
    assert result.aliases_saved == 1


# ------------------------------------------------------------------ new assets


def test_new_asset_requires_moex_client_then_is_created(db_session: Session) -> None:
    report = _simple_buy_report(code="NEWSTK", isin="RU000NEW0001")

    with pytest.raises(AppError) as error:
        commit_import(db_session, report, client=None)
    assert error.value.code == "IMPORT_MOEX_REQUIRED"
    assert _counts(db_session) == (0, 0, 0, 0)

    client = FakeMoexClient()
    result = commit_import(db_session, report, client=client)

    assert result.created_assets == 1
    assert result.imported_deals == 1
    assert client.security_calls == ["NEWSTK"]
    asset = db_session.scalar(select(Asset))
    assert asset is not None
    assert (asset.secid, asset.board, asset.type) == ("NEWSTK", "TQBR", AssetType.STOCK)


def test_allow_skips_survives_moex_failure_for_one_new_asset(db_session: Session) -> None:
    report = _report(
        deals=(
            _deal(row_number=10, trade_number="1", code="AAA", quantity=1),
            _deal(row_number=11, trade_number="2", code="BBB", quantity=1),
        ),
        balances=(
            _balance(row_number=100, code="AAA", isin="RU000AAA0001", credited=1, outgoing=1),
            _balance(row_number=101, code="BBB", isin="RU000BBB0001", credited=1, outgoing=1),
        ),
    )

    result = commit_import(
        db_session,
        report,
        client=FakeMoexClient(fail_secid="BBB"),
        allow_skips=True,
    )

    assert result.imported_deals == 1
    assert result.skipped_deals == 1
    assert result.created_assets == 1
    assert any("BBB" in warning for warning in result.warnings)
    assert db_session.scalar(select(Asset.secid)) == "AAA"
    operation = db_session.scalar(select(Operation))
    assert operation is not None
    assert operation.asset_id == db_session.scalar(select(Asset.id).where(Asset.secid == "AAA"))


def test_percent_bond_price_is_normalized_from_face_value(db_session: Session) -> None:
    bond = _add_asset(
        db_session,
        secid="BOND",
        isin="RU000BOND0001",
        board="TQCB",
        asset_type=AssetType.BOND,
        face_value_kopecks=100_000,
    )
    report = _report(
        deals=(
            _deal(
                trade_number="1",
                code="BOND",
                board="TQCB",
                quantity=1,
                price=Decimal("50"),
                price_currency=PriceType.PERCENT,
            ),
        ),
        balances=(_balance(code="BOND", isin="RU000BOND0001", incoming=0, credited=1, outgoing=1),),
    )

    result = commit_import(db_session, report, client=None)

    assert result.imported_deals == 1
    operation = db_session.scalar(select(Operation))
    assert operation is not None
    assert operation.asset_id == bond.id
    # 1000 RUB face value * 50% = 500 RUB = 500_000_000 micro.
    assert operation.price_micro == 500_000_000
    assert operation.input_price_micro == 50_000_000
    assert operation.input_price_type is PriceType.PERCENT
    assert operation.face_value_kopecks == 100_000


def test_existing_bond_schedule_is_refreshed_before_percent_pricing(
    db_session: Session,
) -> None:
    bond = _add_asset(
        db_session,
        secid="BOND",
        isin="RU000BOND0001",
        board="TQCB",
        asset_type=AssetType.BOND,
        face_value_kopecks=100_000,
    )
    client = FakeMoexClient()
    report = _report(
        deals=(
            _deal(
                row_number=10,
                trade_number="1",
                code="BOND",
                board="TQCB",
                quantity=1,
                price=Decimal("50"),
                price_currency=PriceType.PERCENT,
            ),
            _deal(
                row_number=11,
                trade_number="2",
                code="BOND",
                board="TQCB",
                quantity=1,
                price=Decimal("25"),
                price_currency=PriceType.PERCENT,
                trade_date=date(2025, 3, 11),
            ),
        ),
        balances=(_balance(code="BOND", isin="RU000BOND0001", incoming=0, credited=2, outgoing=2),),
    )

    result = commit_import(db_session, report, client=client)

    assert result.imported_deals == 2
    # Once per asset, even though the report has two deals.
    assert client.bondization_calls == ["BOND"]
    operations = db_session.scalars(select(Operation).order_by(Operation.trade_date)).all()
    assert [operation.price_micro for operation in operations] == [
        500_000_000,
        250_000_000,
    ]
    assert all(operation.asset_id == bond.id for operation in operations)


def test_bond_schedule_with_amortizations_is_still_refreshed(db_session: Session) -> None:
    bond = _add_asset(
        db_session,
        secid="BOND",
        isin="RU000BOND0001",
        board="TQCB",
        asset_type=AssetType.BOND,
        face_value_kopecks=100_000,
    )
    db_session.add(
        BondAmortization(
            asset_id=bond.id,
            amortization_date=date(2025, 1, 15),
            amount_per_unit_kopecks=10_000,
            source=DataSource.MOEX,
            external_id="moex:amortization:BOND:2025-01-15",
        )
    )
    db_session.commit()
    client = FakeMoexClient()

    result = commit_import(
        db_session,
        _report(
            deals=(
                _deal(
                    trade_number="1",
                    code="BOND",
                    board="TQCB",
                    quantity=1,
                    price=Decimal("50"),
                    price_currency=PriceType.PERCENT,
                ),
            ),
            balances=(
                _balance(
                    code="BOND",
                    isin="RU000BOND0001",
                    incoming=0,
                    credited=1,
                    outgoing=1,
                ),
            ),
        ),
        client=client,
    )

    assert result.imported_deals == 1
    assert client.bondization_calls == ["BOND"]


def test_bond_import_syncs_amortization_without_touching_income(
    db_session: Session,
) -> None:
    bond = _add_asset(
        db_session,
        secid="BOND",
        isin="RU000BOND0001",
        board="TQCB",
        asset_type=AssetType.BOND,
        face_value_kopecks=100_000,
    )
    client = FakeMoexClient(bondization=_bond_schedule())
    report = _report(
        deals=(
            _deal(
                trade_number="1",
                code="BOND",
                board="TQCB",
                quantity=1,
                price=Decimal("50"),
                price_currency=PriceType.PERCENT,
            ),
        ),
        balances=(_balance(code="BOND", isin="RU000BOND0001", incoming=0, credited=1, outgoing=1),),
    )

    result = commit_import(db_session, report, client=client)

    assert result.imported_deals == 1
    assert client.bondization_calls == ["BOND"]
    assert db_session.scalar(select(func.count()).select_from(Income)) == 0
    amortizations = db_session.scalars(select(BondAmortization)).all()
    assert len(amortizations) == 1
    assert amortizations[0].asset_id == bond.id
    assert amortizations[0].amount_per_unit_kopecks == 10_000


def test_normal_asset_creation_still_syncs_coupons(db_session: Session) -> None:
    client = FakeMoexClient(bondization=_bond_schedule())

    asset = asset_service.create_from_moex(
        db_session,
        client,
        secid="BOND",
        board="TQCB",
        commit=True,
    )

    assert asset.type is AssetType.BOND
    assert db_session.scalar(select(func.count()).select_from(Income)) == 1
    assert db_session.scalar(select(func.count()).select_from(BondAmortization)) == 1


def test_bondization_failure_with_allow_skips_skips_only_bond_deals(
    db_session: Session,
) -> None:
    _add_asset(
        db_session,
        secid="BOND",
        isin="RU000BOND0001",
        board="TQCB",
        asset_type=AssetType.BOND,
        face_value_kopecks=100_000,
    )
    _add_asset(db_session, secid="OTHER", isin="RU000OTHER001")
    report = _report(
        deals=(
            _deal(row_number=10, trade_number="1", code="BOND", board="TQCB", quantity=1),
            _deal(row_number=11, trade_number="2", code="OTHER", quantity=1),
        ),
        balances=(
            _balance(row_number=100, code="BOND", isin="RU000BOND0001", credited=1, outgoing=1),
            _balance(
                row_number=101,
                code="OTHER",
                isin="RU000OTHER001",
                credited=1,
                outgoing=1,
            ),
        ),
    )

    with pytest.raises(AppError) as error:
        commit_import(
            db_session,
            report,
            client=FakeMoexClient(fail_bondization="BOND"),
        )

    assert error.value.code == "IMPORT_ASSET_UNRESOLVED"
    assert error.value.status_code == 502
    assert "transport" not in f"{error.value.message} {error.value.details}"
    assert "http://" not in f"{error.value.message} {error.value.details}"

    result = commit_import(
        db_session,
        report,
        client=FakeMoexClient(fail_bondization="BOND"),
        allow_skips=True,
    )

    assert result.imported_deals == 1
    assert result.skipped_deals == 1
    assert any("BOND" in warning for warning in result.warnings)
    operations = db_session.scalars(
        select(Operation).where(Operation.source == OperationSource.BROKER)
    ).all()
    assert len(operations) == 1
    assert operations[0].asset_id == db_session.scalar(
        select(Asset.id).where(Asset.secid == "OTHER")
    )


def test_unresolved_deal_is_skipped_with_allow_skips(db_session: Session) -> None:
    _add_asset(db_session, secid="OTHER", isin="RU000OTHER001")
    report = _report(
        deals=(
            _deal(row_number=10, trade_number="1", code="XX0000000001", quantity=1),
            _deal(row_number=11, trade_number="2", code="OTHER", quantity=1),
        ),
        balances=(
            _balance(
                row_number=101,
                code="OTHER",
                isin="RU000OTHER001",
                credited=1,
                outgoing=1,
            ),
        ),
    )

    result = commit_import(db_session, report, client=None, allow_skips=True)

    assert result.imported_deals == 1
    assert result.skipped_deals == 1
    assert db_session.scalar(select(func.count()).select_from(Income)) == 0


# -------------------------------------------------------------------- rollback


def test_invalid_existing_history_rolls_back_the_import(db_session: Session) -> None:
    asset = _add_asset(db_session)
    portfolio = portfolio_service.ensure_default_portfolio(db_session)
    price_micro = rubles_to_micro(Decimal("100"))
    db_session.add(
        Operation(
            portfolio_id=portfolio.id,
            asset_id=asset.id,
            type=OperationType.SELL,
            trade_date=date(2024, 12, 15),
            quantity=5,
            price_micro=price_micro,
            input_price_micro=price_micro,
            input_price_type=PriceType.RUB,
            source=OperationSource.MANUAL,
        )
    )
    db_session.commit()

    with pytest.raises(AppError) as error:
        commit_import(db_session, _simple_buy_report(), client=None)

    assert error.value.code == "IMPORT_CONFLICT"
    operations = db_session.scalars(select(Operation)).all()
    assert len(operations) == 1
    assert operations[0].source is OperationSource.MANUAL
    assert db_session.scalar(select(func.count()).select_from(BrokerAssetAlias)) == 0


def test_operations_are_inserted_in_trade_time_order(db_session: Session) -> None:
    _add_asset(db_session)
    report = _report(
        deals=(
            _deal(
                row_number=10,
                trade_number="1",
                side=OperationType.SELL,
                quantity=5,
                trade_time=time(11, 0),
            ),
            _deal(
                row_number=11,
                trade_number="2",
                side=OperationType.BUY,
                quantity=5,
                trade_time=time(9, 0),
            ),
        ),
        balances=(_balance(incoming=0, credited=5, debited=5, outgoing=0),),
    )

    result = commit_import(db_session, report, client=None)

    assert result.imported_deals == 2
    operations = db_session.scalars(
        select(Operation).where(Operation.source == OperationSource.BROKER).order_by(Operation.id)
    ).all()
    assert [operation.type for operation in operations] == [
        OperationType.BUY,
        OperationType.SELL,
    ]


def test_failed_asset_in_the_middle_rolls_everything_back(db_session: Session) -> None:
    report = _report(
        deals=(
            _deal(row_number=10, trade_number="1", code="AAA", quantity=1),
            _deal(row_number=11, trade_number="2", code="BBB", quantity=1),
        ),
        balances=(
            _balance(row_number=100, code="AAA", isin="RU000AAA0001", credited=1, outgoing=1),
            _balance(row_number=101, code="BBB", isin="RU000BBB0001", credited=1, outgoing=1),
        ),
    )

    with pytest.raises(AppError) as error:
        commit_import(db_session, report, client=FakeMoexClient(fail_secid="BBB"))

    assert error.value.code == "IMPORT_ASSET_UNRESOLVED"
    assert error.value.details == {
        "code": "BBB",
        "board": "TQBR",
        "error_type": "RuntimeError",
    }
    assert "transport" not in error.value.message
    assert "http://" not in f"{error.value.message} {error.value.details}"
    assert _counts(db_session) == (0, 0, 0, 0)

    # The session stays usable and no partially flushed rows survive.
    db_session.rollback()
    assert _counts(db_session) == (0, 0, 0, 0)


# ------------------------------------------------------------------- snapshots


def test_snapshots_from_import_date_are_invalidated_and_today_recomputed(
    db_session: Session,
) -> None:
    _add_asset(db_session)
    portfolio = portfolio_service.ensure_default_portfolio(db_session)
    for snapshot_date in (date(2025, 2, 1), TRADE_DATE, date(2025, 6, 1)):
        snapshot_service.upsert_snapshot(
            db_session,
            snapshot_date,
            market_value_kopecks=10_000,
            invested_kopecks=10_000,
            income_paid_kopecks=0,
        )
    db_session.commit()

    commit_import(db_session, _simple_buy_report(), client=None)

    dates = set(db_session.scalars(select(PortfolioSnapshot.snapshot_date)))
    assert date(2025, 2, 1) in dates
    assert TRADE_DATE not in dates
    assert date(2025, 6, 1) not in dates
    assert today_local() in dates
    assert all(
        snapshot.portfolio_id == portfolio.id
        for snapshot in db_session.scalars(select(PortfolioSnapshot))
    )


def test_snapshot_failure_does_not_roll_back_the_import(
    db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    _add_asset(db_session)

    def fail(*_args: object, **_kwargs: object) -> None:
        raise RuntimeError("snapshot broke")

    monkeypatch.setattr(snapshot_service, "compute_and_store", fail)

    result = commit_import(db_session, _simple_buy_report(), client=None)

    assert result.imported_deals == 1
    assert db_session.scalar(select(func.count()).select_from(Operation)) == 1


def test_income_is_never_touched(db_session: Session) -> None:
    asset = _add_asset(db_session)
    portfolio = portfolio_service.ensure_default_portfolio(db_session)
    income = Income(
        portfolio_id=portfolio.id,
        asset_id=asset.id,
        kind=IncomeKind.COUPON,
        status=IncomeStatus.EXPECTED,
        amount_per_unit_micro=1_000_000,
        currency="RUB",
        record_date=date(2025, 5, 1),
        pay_date=date(2025, 5, 10),
        source=DataSource.MANUAL,
    )
    db_session.add(income)
    db_session.commit()
    income_id = income.id

    commit_import(db_session, _simple_buy_report(), client=None)

    stored = db_session.get(Income, income_id)
    assert stored is not None
    assert stored.status is IncomeStatus.EXPECTED
    assert stored.pay_date == date(2025, 5, 10)
    assert db_session.scalar(select(func.count()).select_from(Income)) == 1


def test_report_without_deals_is_rejected(db_session: Session) -> None:
    with pytest.raises(AppError) as error:
        commit_import(db_session, _report(), client=None)

    assert error.value.code == "IMPORT_NO_DEALS"
    assert _counts(db_session) == (0, 0, 0, 0)
