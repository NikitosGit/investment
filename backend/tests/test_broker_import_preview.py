"""Preview tests for the broker import service (stage 2b).

The sanitized 2025 fixture pins the classification of a real report; synthetic
``ParsedReport`` objects cover the chain, corporate actions, oversells,
duplicates, aliases and percent pricing without any XLSX parsing. Every test
is read-only for the database.
"""

import socket
from dataclasses import asdict
from datetime import date, time
from decimal import Decimal
from pathlib import Path

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.enums import AssetType, OperationSource, OperationType, PriceType
from app.core.money import rubles_to_micro
from app.db.models.asset import Asset
from app.db.models.broker_alias import BrokerAssetAlias
from app.db.models.income import Income
from app.db.models.operation import Operation
from app.providers.broker import ParsedBalance, ParsedDeal, ParsedReport, parse_tbank_report
from app.services import portfolio_service
from app.services.broker_import_service import (
    AssetResolution,
    BrokerChainRow,
    BrokerDealPreview,
    BrokerImportPreview,
    ChainStatus,
    DealStatus,
    PreviewIssueCode,
    broker_key,
    build_preview,
    external_id_for,
)

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "broker" / "tbank_2025_sanitized.xlsx"

PERIOD_FROM = date(2025, 1, 1)
PERIOD_TO = date(2025, 12, 31)


@pytest.fixture(scope="module")
def report() -> ParsedReport:
    """Parse the sanitized report once; previews never mutate it."""

    return parse_tbank_report(FIXTURE)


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
    trade_date: date = date(2025, 3, 10),
    trade_time: time | None = None,
    settlement_currency: str = "RUB",
    settlement_type: str = "CLR",
    venue: str = "ММВБ",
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
        commissions=[],
        note=None,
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
    name: str | None = None,
) -> ParsedBalance:
    if outgoing is None:
        outgoing = incoming + credited - debited
    return ParsedBalance(
        row_number=row_number,
        name=name or f"Актив {code}",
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
    broker: str = "Т-Банк",
) -> ParsedReport:
    return ParsedReport(
        broker=broker,
        period_from=PERIOD_FROM,
        period_to=PERIOD_TO,
        report_date=None,
        deals=list(deals),
        balances=list(balances),
    )


def _add_asset(
    session: Session,
    *,
    secid: str = "TEST",
    isin: str | None = "RU000TEST0001",
    board: str = "TQBR",
    asset_type: AssetType = AssetType.STOCK,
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
    )
    session.add(asset)
    session.commit()
    return asset


def _add_operation(
    session: Session,
    asset: Asset,
    *,
    operation_type: OperationType = OperationType.BUY,
    trade_date: date = date(2025, 3, 10),
    quantity: int = 10,
    price: Decimal = Decimal("100"),
    external_id: str | None = None,
    source: OperationSource = OperationSource.MANUAL,
) -> Operation:
    portfolio = portfolio_service.ensure_default_portfolio(session, commit=False)
    price_micro = rubles_to_micro(price)
    operation = Operation(
        portfolio_id=portfolio.id,
        asset_id=asset.id,
        type=operation_type,
        trade_date=trade_date,
        quantity=quantity,
        price_micro=price_micro,
        input_price_micro=price_micro,
        input_price_type=PriceType.RUB,
        face_value_kopecks=None,
        external_id=external_id,
        source=source,
    )
    session.add(operation)
    session.commit()
    return operation


def _chain_row(preview: BrokerImportPreview, code: str) -> BrokerChainRow:
    return next(row for row in preview.chain if row.code == code)


def _deal_by_number(preview: BrokerImportPreview, trade_number: str) -> BrokerDealPreview:
    return next(deal for deal in preview.deals if deal.trade_number == trade_number)


# --------------------------------------------------------------------- fixture


def test_fixture_deal_classification(db_session: Session, report: ParsedReport) -> None:
    preview = build_preview(db_session, report)

    assert preview.broker == "Т-Банк"
    assert preview.broker_key == "tbank"
    assert preview.period_from == PERIOD_FROM
    assert preview.period_to == PERIOD_TO
    assert preview.counts.deals_total == 167
    assert preview.counts.deals_importable == 160
    assert preview.counts.deals_import == 160
    assert preview.counts.deals_skipped == 6
    assert preview.counts.deals_duplicate == 0
    assert preview.counts.deals_error == 1
    assert preview.counts.adjustments_total == 1
    assert preview.counts.adjustments_in == 1
    assert preview.counts.adjustments_out == 0
    assert len(preview.deals) == 167
    assert all(deal.external_id == f"broker:tbank:{deal.trade_number}" for deal in preview.deals)


def test_fixture_skips_funds_but_imports_repo_by_isin(
    db_session: Session, report: ParsedReport
) -> None:
    preview = build_preview(db_session, report)

    skipped = [deal for deal in preview.deals if deal.status is DealStatus.SKIPPED]
    assert len(skipped) == 6
    assert all(deal.board == "TQTF" for deal in skipped)
    assert all("Фонд" in (deal.reason or "") for deal in skipped)
    assert all(issue.severity == "warning" for deal in skipped for issue in deal.issues)
    assert all(
        issue.code == PreviewIssueCode.DEAL_SKIPPED for deal in skipped for issue in deal.issues
    )

    repo = next(deal for deal in preview.deals if deal.trade_number == "DEXY83TLB4KF7T8BPUFZ")
    assert repo.status is DealStatus.IMPORT
    assert repo.board is None
    assert repo.code == "NVTK"
    assert repo.isin == "RU000A0DKVS5"
    assert [issue.code for issue in repo.issues] == [PreviewIssueCode.VENUE_MAPPED]
    assert repo.issues[0].severity == "warning"


def test_fixture_enpg_sale_is_blocked_by_missing_opening(
    db_session: Session, report: ParsedReport
) -> None:
    preview = build_preview(db_session, report)

    deal = next(deal for deal in preview.deals if deal.code == "ENPG")
    assert deal.status is DealStatus.ERROR
    assert deal.asset_resolution is AssetResolution.WILL_CREATE
    assert [issue.code for issue in deal.issues] == [PreviewIssueCode.INSUFFICIENT_QUANTITY]
    assert deal.issues[0].severity == "error"
    assert "Нет входящего остатка" in (deal.reason or "")

    row = _chain_row(preview, "ENPG")
    assert row.status is ChainStatus.MISSING_IN_DB
    assert row.severity == "error"
    assert preview.counts.deals_importable == 160


def test_fixture_chain_statuses(db_session: Session, report: ParsedReport) -> None:
    preview = build_preview(db_session, report)

    assert preview.chain_ok is False
    assert preview.can_commit is False
    assert preview.requires_confirmation is True

    statuses = {row.status for row in preview.chain}
    assert ChainStatus.MISSING_IN_DB in statuses
    assert ChainStatus.UNSUPPORTED in statuses
    assert ChainStatus.CORPORATE_ACTION not in statuses
    assert ChainStatus.OVERSOLD not in statuses

    ozon = _chain_row(preview, "OZON")
    assert ozon.status is ChainStatus.OK
    assert ozon.severity is None
    assert (ozon.opening_report, ozon.credited, ozon.debited) == (0, 2, 0)
    assert (ozon.deals_net, ozon.non_deal_net) == (0, 2)
    assert ozon.report_closing == 2
    assert "корректировка" in ozon.reason.lower()

    ozon_adjustment = next(item for item in preview.adjustments if item.code == "OZON")
    assert ozon_adjustment.direction.value == "IN"
    assert ozon_adjustment.quantity == 2
    assert ozon_adjustment.status.value == "PLANNED"
    assert ozon_adjustment.asset_resolution is AssetResolution.WILL_CREATE

    ozon_old = _chain_row(preview, "OZONOLD")
    assert ozon_old.status is ChainStatus.OK
    assert ozon_old.severity == "warning"
    assert ozon_old.non_deal_net == -2

    nvtk = _chain_row(preview, "NVTK")
    assert nvtk.status is ChainStatus.MISSING_IN_DB
    assert nvtk.severity == "error"
    assert (nvtk.opening_report, nvtk.credited, nvtk.report_closing) == (17, 3, 20)

    for code in ("SBRB", "TMOS"):
        row = _chain_row(preview, code)
        assert row.status is ChainStatus.UNSUPPORTED
        assert row.severity == "warning"

    # TMOS and TMOS@ share an ISIN and are reconciled as one position.
    assert _chain_row(preview, "TMOS").opening_report == 9700
    assert sum(1 for row in preview.chain if row.code.startswith("TMOS")) == 1


def test_fixture_corporate_action_with_prior_chain(
    db_session: Session, report: ParsedReport
) -> None:
    enpg = _add_asset(db_session, secid="ENPG", isin="RU000A100K72")
    _add_operation(db_session, enpg, trade_date=date(2024, 6, 1), quantity=5)
    ozon_old = _add_asset(db_session, secid="OZONOLD", isin="US69269L1044")
    _add_operation(db_session, ozon_old, trade_date=date(2024, 6, 1), quantity=2)

    preview = build_preview(db_session, report)

    enpg_row = _chain_row(preview, "ENPG")
    assert enpg_row.status is ChainStatus.OK
    assert any(deal.code == "ENPG" and deal.status is DealStatus.IMPORT for deal in preview.deals)

    ozon = _chain_row(preview, "OZON")
    assert ozon.status is ChainStatus.OK
    assert ozon.severity is None
    ozon_old_row = _chain_row(preview, "OZONOLD")
    assert ozon_old_row.status is ChainStatus.OK
    assert ozon_old_row.severity is None
    assert ozon_old_row.non_deal_net == -2

    adjustments = {item.code: item for item in preview.adjustments}
    assert (adjustments["OZON"].direction.value, adjustments["OZON"].quantity) == ("IN", 2)
    assert (adjustments["OZONOLD"].direction.value, adjustments["OZONOLD"].quantity) == (
        "OUT",
        2,
    )

    assert not any(
        issue.code == PreviewIssueCode.CHAIN_MISMATCH
        for issue in preview.issues
        if issue.details.get("code") in {"OZON", "OZONOLD"}
    )
    assert preview.requires_confirmation is True
    # Other assets still need the 2024 chain, so the report is not commit-ready.
    assert preview.can_commit is False


def test_fixture_assets_resolution(db_session: Session, report: ParsedReport) -> None:
    preview = build_preview(db_session, report)

    assert preview.counts.assets_total == 34
    by_code = {asset.code: asset for asset in preview.assets}
    assert by_code["NVTK"].status is AssetResolution.WILL_CREATE
    assert by_code["SBRB"].status is AssetResolution.UNSUPPORTED
    assert by_code["TMOS"].status is AssetResolution.UNSUPPORTED
    assert sum(1 for asset in preview.assets if asset.status is AssetResolution.WILL_CREATE) == 32
    assert by_code["SBERP"].deal_count == 7
    assert by_code["SBERP"].asset_id is None


def test_preview_does_not_write_and_stays_offline(
    db_session: Session,
    report: ParsedReport,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def forbidden(*_args: object, **_kwargs: object) -> None:
        raise AssertionError("preview must not use the network or write to the database")

    report_before = asdict(report)
    assert not db_session.new and not db_session.dirty

    monkeypatch.setattr(socket.socket, "connect", forbidden)
    monkeypatch.setattr(socket, "create_connection", forbidden)
    monkeypatch.setattr(Session, "add", forbidden)
    monkeypatch.setattr(Session, "flush", forbidden)
    monkeypatch.setattr(Session, "commit", forbidden)
    monkeypatch.setattr(Session, "delete", forbidden)

    def counts() -> tuple[int, int, int, int]:
        return (
            db_session.scalar(select(func.count(Operation.id))) or 0,
            db_session.scalar(select(func.count(Asset.id))) or 0,
            db_session.scalar(select(func.count(Income.id))) or 0,
            db_session.scalar(select(func.count(BrokerAssetAlias.id))) or 0,
        )

    before = counts()
    preview = build_preview(db_session, report)
    after = counts()

    assert before == after == (0, 0, 0, 0)
    assert not db_session.new and not db_session.dirty
    assert asdict(report) == report_before
    assert preview.counts.deals_total == 167


# --------------------------------------------------------------------- chain


def test_first_report_with_zero_opening_is_importable(db_session: Session) -> None:
    report = _report(
        deals=(_deal(trade_number="1", quantity=10),),
        balances=(_balance(incoming=0, credited=10, outgoing=10),),
    )

    preview = build_preview(db_session, report)

    assert preview.chain_ok is True
    assert preview.can_commit is True
    assert preview.requires_confirmation is False
    assert preview.counts.deals_importable == 1
    row = _chain_row(preview, "TEST")
    assert row.status is ChainStatus.OK
    assert (row.opening_db, row.deals_net, row.computed_closing, row.report_closing) == (
        0,
        10,
        10,
        10,
    )
    assert row.non_deal_net == 0


def test_report_after_import_matches_opening(db_session: Session) -> None:
    asset = _add_asset(db_session)
    _add_operation(db_session, asset, trade_date=date(2024, 12, 15), quantity=10)

    report = _report(
        deals=(
            _deal(
                trade_number="2",
                side=OperationType.SELL,
                quantity=5,
                trade_date=date(2025, 4, 1),
            ),
        ),
        balances=(_balance(incoming=10, debited=5, outgoing=5),),
    )

    preview = build_preview(db_session, report)

    assert preview.can_commit is True
    row = _chain_row(preview, "TEST")
    assert row.status is ChainStatus.OK
    assert (row.opening_db, row.deals_net, row.computed_closing) == (10, -5, 5)
    assert _deal_by_number(preview, "2").status is DealStatus.IMPORT


def test_out_of_order_report_is_blocked(db_session: Session) -> None:
    report = _report(balances=(_balance(incoming=10, outgoing=10),))

    preview = build_preview(db_session, report)

    row = _chain_row(preview, "TEST")
    assert row.status is ChainStatus.MISSING_IN_DB
    assert row.severity == "error"
    assert preview.chain_ok is False
    assert preview.can_commit is False


def test_extra_position_in_db_is_error(db_session: Session) -> None:
    asset = _add_asset(db_session)
    _add_operation(db_session, asset, trade_date=date(2024, 12, 15), quantity=5)

    report = _report(balances=(_balance(incoming=0, outgoing=0),))

    preview = build_preview(db_session, report)

    row = _chain_row(preview, "TEST")
    assert row.status is ChainStatus.EXTRA_IN_DB
    assert row.severity == "error"
    assert preview.can_commit is False


def test_oversell_with_matching_opening_is_deal_error(db_session: Session) -> None:
    asset = _add_asset(db_session)
    _add_operation(db_session, asset, trade_date=date(2024, 12, 15), quantity=10)

    report = _report(
        deals=(_deal(trade_number="3", side=OperationType.SELL, quantity=15),),
        balances=(_balance(incoming=10, debited=15, outgoing=-5),),
    )

    preview = build_preview(db_session, report)

    deal = _deal_by_number(preview, "3")
    assert deal.status is DealStatus.ERROR
    assert [issue.code for issue in deal.issues] == [PreviewIssueCode.INSUFFICIENT_QUANTITY]
    assert "Недостаточно бумаг" in (deal.reason or "")
    assert preview.counts.deals_importable == 0
    assert preview.counts.deals_error == 1

    row = _chain_row(preview, "TEST")
    assert row.status is ChainStatus.OVERSOLD
    assert row.severity == "error"
    assert "сделка №3" in row.reason
    assert preview.can_commit is False


def test_oversell_with_missing_opening_reports_missing_first(db_session: Session) -> None:
    report = _report(
        deals=(_deal(trade_number="4", side=OperationType.SELL, quantity=5),),
        balances=(_balance(incoming=5, debited=5, outgoing=0),),
    )

    preview = build_preview(db_session, report)

    deal = _deal_by_number(preview, "4")
    assert deal.status is DealStatus.ERROR
    assert "Нет входящего остатка" in (deal.reason or "")
    row = _chain_row(preview, "TEST")
    assert row.status is ChainStatus.MISSING_IN_DB
    assert preview.counts.deals_importable == 0


def test_unsupported_board_does_not_block(db_session: Session) -> None:
    report = _report(
        deals=(
            _deal(
                trade_number="5",
                code="TMOS",
                board="TQTF",
                quantity=10,
            ),
        ),
        balances=(_balance(code="TMOS", isin="RU000TF00001", incoming=0, outgoing=0),),
    )

    preview = build_preview(db_session, report)

    deal = _deal_by_number(preview, "5")
    assert deal.status is DealStatus.SKIPPED
    assert deal.asset_resolution is AssetResolution.UNSUPPORTED
    assert [issue.code for issue in deal.issues] == [PreviewIssueCode.DEAL_SKIPPED]
    assert deal.issues[0].severity == "warning"
    assert preview.chain_ok is True
    assert preview.can_commit is True
    assert preview.requires_confirmation is True
    assert preview.counts.deals_skipped == 1
    assert preview.chain[0].status is ChainStatus.UNSUPPORTED
    assert not preview.adjustments


def test_corporate_action_becomes_planned_adjustment(db_session: Session) -> None:
    _add_asset(db_session, secid="TEST2", isin="RU000TEST0002")
    report = _report(
        deals=(_deal(trade_number="19", code="TEST", quantity=1),),
        balances=(
            _balance(code="TEST", isin="RU000TEST0001", incoming=0, credited=1, outgoing=1),
            _balance(code="TEST2", isin="RU000TEST0002", incoming=0, credited=2, outgoing=2),
        ),
    )

    preview = build_preview(db_session, report)

    row = _chain_row(preview, "TEST2")
    assert row.status is ChainStatus.OK
    assert row.severity is None
    assert (row.credited, row.debited, row.deals_net, row.non_deal_net) == (2, 0, 0, 2)
    adjustment = next(item for item in preview.adjustments if item.code == "TEST2")
    assert (adjustment.direction.value, adjustment.quantity) == ("IN", 2)
    assert adjustment.status.value == "PLANNED"
    assert _chain_row(preview, "TEST").status is ChainStatus.OK
    assert preview.chain_ok is True
    assert preview.can_commit is True
    assert preview.requires_confirmation is False


def test_transfer_cannot_hide_a_real_shortfall(db_session: Session) -> None:
    report = _report(
        deals=(_deal(trade_number="6", quantity=10),),
        balances=(
            _balance(row_number=100, code="OLD", isin="RU000TEST0001"),
            _balance(
                row_number=101,
                code="NEW",
                isin="RU000TEST0001",
                incoming=0,
                outgoing=5,
            ),
        ),
    )

    preview = build_preview(db_session, report)

    row = preview.chain[0]
    assert row.status is ChainStatus.MISMATCH
    assert row.severity == "error"
    assert any(issue.code == PreviewIssueCode.BALANCE_INCONSISTENT for issue in preview.issues)
    assert all(chain.status is not ChainStatus.TRANSFER for chain in preview.chain)
    assert preview.can_commit is False


def test_deal_without_balance_row_is_mismatch(db_session: Session) -> None:
    report = _report(deals=(_deal(trade_number="7", quantity=10),))

    preview = build_preview(db_session, report)

    row = preview.chain[0]
    assert row.status is ChainStatus.MISMATCH
    assert row.severity == "error"
    assert "3.1" in row.reason
    assert preview.can_commit is False


def test_sell_before_buy_is_ordered_by_trade_time(db_session: Session) -> None:
    report = _report(
        deals=(
            _deal(
                row_number=20,
                trade_number="8",
                side=OperationType.SELL,
                quantity=5,
                trade_time=time(9, 0),
            ),
            _deal(
                row_number=10,
                trade_number="9",
                quantity=5,
                trade_time=time(11, 0),
            ),
        ),
        balances=(_balance(incoming=0, credited=5, debited=5, outgoing=0),),
    )

    preview = build_preview(db_session, report)

    assert _deal_by_number(preview, "8").status is DealStatus.ERROR
    assert _deal_by_number(preview, "9").status is DealStatus.IMPORT
    assert _chain_row(preview, "TEST").status is ChainStatus.OVERSOLD


def test_no_deals_report_is_blocked(db_session: Session) -> None:
    preview = build_preview(db_session, _report())

    assert preview.counts.deals_total == 0
    assert preview.can_commit is False
    assert [issue.code for issue in preview.issues] == [PreviewIssueCode.NO_DEALS]
    assert preview.issues[0].severity == "error"


# ---------------------------------------------------------------- duplicates


def test_db_duplicate_is_not_an_error(db_session: Session) -> None:
    asset = _add_asset(db_session)
    _add_operation(
        db_session,
        asset,
        external_id="broker:tbank:10",
        source=OperationSource.BROKER,
    )

    report = _report(
        deals=(_deal(trade_number="10", quantity=10),),
        balances=(_balance(incoming=0, credited=10, outgoing=10),),
    )

    preview = build_preview(db_session, report)

    deal = _deal_by_number(preview, "10")
    assert deal.status is DealStatus.DUPLICATE
    assert deal.asset_resolution is AssetResolution.EXISTING
    assert preview.counts.deals_duplicate == 1
    assert preview.counts.deals_importable == 0
    assert preview.can_commit is True


def test_manual_duplicate_is_warning_only(db_session: Session) -> None:
    asset = _add_asset(db_session)
    _add_operation(
        db_session,
        asset,
        trade_date=date(2025, 3, 10),
        quantity=10,
        price=Decimal("100"),
    )

    report = _report(
        deals=(_deal(trade_number="11", quantity=10),),
        balances=(_balance(incoming=0, credited=10, outgoing=10),),
    )

    preview = build_preview(db_session, report)

    deal = _deal_by_number(preview, "11")
    assert deal.status is DealStatus.IMPORT
    assert [issue.code for issue in deal.issues] == [PreviewIssueCode.MANUAL_DUPLICATE]
    assert deal.issues[0].severity == "warning"
    assert preview.can_commit is True


def test_duplicate_trade_number_inside_file_is_error(db_session: Session) -> None:
    report = _report(
        deals=(
            _deal(row_number=10, trade_number="12", quantity=5),
            _deal(row_number=11, trade_number="12", quantity=5),
        ),
        balances=(_balance(incoming=0, credited=10, outgoing=10),),
    )

    preview = build_preview(db_session, report)

    deals = [deal for deal in preview.deals if deal.trade_number == "12"]
    assert [deal.status for deal in deals] == [DealStatus.IMPORT, DealStatus.ERROR]
    assert [issue.code for issue in deals[1].issues] == [PreviewIssueCode.DUPLICATE_IN_FILE]
    assert deals[1].issues[0].severity == "error"
    assert preview.can_commit is False


# -------------------------------------------------------------------- aliases


def test_alias_resolves_asset_and_is_not_written(db_session: Session) -> None:
    asset = _add_asset(db_session)
    db_session.add(BrokerAssetAlias(broker="tbank", code="SBR", asset_id=asset.id))
    db_session.commit()

    report = _report(
        deals=(_deal(trade_number="13", code="SBR", quantity=10),),
        balances=(_balance(code="SBR", incoming=0, credited=10, outgoing=10),),
    )

    preview = build_preview(db_session, report)

    deal = _deal_by_number(preview, "13")
    assert deal.asset_resolution is AssetResolution.ALIAS
    assert deal.asset_id == asset.id
    assert preview.assets[0].asset_id == asset.id
    assert db_session.scalar(select(func.count(BrokerAssetAlias.id))) == 1


def test_percent_price_and_amounts_are_preserved(db_session: Session) -> None:
    report = _report(
        deals=(
            _deal(
                trade_number="14",
                code="BOND",
                board="TQCB",
                quantity=1,
                price=Decimal("101.093800"),
                price_currency=PriceType.PERCENT,
            ),
        ),
        balances=(_balance(code="BOND", isin="RU000BOND0001", incoming=0, credited=1, outgoing=1),),
    )

    preview = build_preview(db_session, report)

    deal = _deal_by_number(preview, "14")
    assert deal.price_currency is PriceType.PERCENT
    assert deal.price == Decimal("101.093800")
    assert deal.amount_no_akd == Decimal("101.09")
    assert deal.amount_total == Decimal("101.09")
    assert deal.akd == Decimal("0.00")
    assert deal.settlement_currency == "RUB"
    assert deal.isin == "RU000BOND0001"
    assert deal.status is DealStatus.IMPORT
    assert deal.asset_resolution is AssetResolution.WILL_CREATE
    assert preview.can_commit is True


def test_percent_price_on_stock_board_is_error(db_session: Session) -> None:
    report = _report(
        deals=(
            _deal(
                trade_number="15",
                board="TQBR",
                price=Decimal("100"),
                price_currency=PriceType.PERCENT,
            ),
        ),
        balances=(_balance(incoming=0, credited=10, outgoing=10),),
    )

    preview = build_preview(db_session, report)

    deal = _deal_by_number(preview, "15")
    assert deal.status is DealStatus.ERROR
    assert [issue.code for issue in deal.issues] == [PreviewIssueCode.PRICE_TYPE_UNSUPPORTED]
    assert preview.can_commit is False


def test_non_rub_settlement_currency_is_skipped(db_session: Session) -> None:
    report = _report(
        deals=(_deal(trade_number="16", settlement_currency="USD"),),
        balances=(_balance(incoming=0, outgoing=0),),
    )

    preview = build_preview(db_session, report)

    deal = _deal_by_number(preview, "16")
    assert deal.status is DealStatus.SKIPPED
    assert "USD" in (deal.reason or "")
    assert [issue.code for issue in deal.issues] == [PreviewIssueCode.DEAL_SKIPPED]
    assert preview.can_commit is True


def test_unknown_isin_code_is_unresolved(db_session: Session) -> None:
    report = _report(
        deals=(_deal(trade_number="17", code="XX0000000001"),),
    )

    preview = build_preview(db_session, report)

    deal = _deal_by_number(preview, "17")
    assert deal.status is DealStatus.ERROR
    assert deal.asset_resolution is AssetResolution.UNRESOLVED
    assert [issue.code for issue in deal.issues] == [PreviewIssueCode.ASSET_UNRESOLVED]
    assert preview.counts.deals_importable == 0


def test_isin_like_ticker_is_not_confused_with_isin(db_session: Session) -> None:
    report = _report(
        deals=(_deal(trade_number="18", code="SU26221RMFS0", board="TQOB"),),
        balances=(
            _balance(
                code="SU26221RMFS0",
                isin="RU000A0JXFM1",
                incoming=0,
                credited=10,
                outgoing=10,
            ),
        ),
    )

    preview = build_preview(db_session, report)

    deal = _deal_by_number(preview, "18")
    assert deal.status is DealStatus.IMPORT
    assert deal.code == "SU26221RMFS0"
    assert deal.isin == "RU000A0JXFM1"
    assert not any(
        issue.code == PreviewIssueCode.ASSET_IDENTIFIED_BY_ISIN for issue in preview.issues
    )


def test_external_id_is_limited_to_128_characters() -> None:
    long_report = _report(broker="Очень длинное юридическое имя брокера " * 5)
    key = broker_key(long_report)
    deal = _deal(trade_number="9" * 140)

    external_id = external_id_for(key, deal)

    assert len(external_id) <= 128
    assert external_id == external_id_for(key, deal)
    assert external_id != external_id_for(key, _deal(trade_number="8" * 140))
    assert external_id.startswith("broker:")
