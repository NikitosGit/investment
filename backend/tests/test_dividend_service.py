"""Dividend synchronization service tests with an in-memory source."""

from datetime import date
from typing import Any

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.enums import AssetType, DataSource, IncomeKind, IncomeStatus, OperationType, PriceType
from app.db.models.asset import Asset
from app.db.models.income import Income
from app.db.models.operation import Operation
from app.providers.dividends import DividendInfo
from app.providers.tradealmanac.errors import TradeAlmanacUnavailable
from app.services import dividend_service, portfolio_service

from income_helpers import buy, make_asset, make_paid  # isort: skip

TODAY = date(2026, 6, 15)
RECORD_DATE = date(2025, 7, 18)


class FakeSource:
    """Stand-in for a dividend provider; records calls and raises on demand."""

    def __init__(self, values: dict[str, list[DividendInfo] | Exception]) -> None:
        self.values = values
        self.calls: list[str] = []

    def get_dividends(self, secid: str) -> list[DividendInfo]:
        self.calls.append(secid)
        value = self.values.get(secid, [])
        if isinstance(value, Exception):
            raise value
        return value


def _source(dividends: list[DividendInfo] | None = None) -> FakeSource:
    return FakeSource({"SBER": dividends or [_dividend()]})


def _dividend(**overrides: Any) -> DividendInfo:
    values: dict[str, Any] = {
        "secid": "SBER",
        "record_date": RECORD_DATE,
        "amount_per_unit_micro": 34_840_000,
        "currency": "RUB",
        "payment_date": None,
    }
    values.update(overrides)
    return DividendInfo(**values)


@pytest.fixture
def fixed_today(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(dividend_service, "today_local", lambda: TODAY)


def sell(session: Session, asset: Asset, *, quantity: int, trade_date: date) -> Operation:
    portfolio = portfolio_service.ensure_default_portfolio(session)
    operation = Operation(
        portfolio_id=portfolio.id,
        asset_id=asset.id,
        type=OperationType.SELL,
        trade_date=trade_date,
        quantity=quantity,
        price_micro=100_000_000,
        input_price_micro=100_000_000,
        input_price_type=PriceType.RUB,
    )
    session.add(operation)
    session.commit()
    return operation


def test_sync_uses_position_on_registry_close_date(
    db_session: Session,
    fixed_today: None,
) -> None:
    asset = make_asset(db_session)
    buy(db_session, asset, quantity=20, trade_date=date(2025, 1, 10))
    # A sale after the registry close date must not reduce the dividend.
    sell(db_session, asset, quantity=5, trade_date=date(2025, 8, 1))
    source = _source()

    stats = dividend_service.sync_dividends(db_session, source, asset)
    db_session.commit()

    assert stats.updated == 1
    assert stats.total_kopecks == 69_680
    income = db_session.scalars(select(Income)).one()
    assert income.kind is IncomeKind.DIVIDEND
    assert income.status is IncomeStatus.PAID
    assert income.source is DataSource.MOEX
    assert income.quantity == 20
    assert income.amount_per_unit_micro == 34_840_000
    assert income.amount_total_kopecks == 69_680
    assert income.record_date == RECORD_DATE
    assert income.pay_date == RECORD_DATE
    assert income.external_id == "tradealmanac:dividend:SBER:2025-07-18"
    assert source.calls == ["SBER"]


def test_sync_uses_payment_date_when_provider_returns_it(
    db_session: Session,
    fixed_today: None,
) -> None:
    asset = make_asset(db_session)
    buy(db_session, asset, quantity=20, trade_date=date(2025, 1, 10))
    source = _source([_dividend(payment_date=date(2025, 8, 1))])

    dividend_service.sync_dividends(db_session, source, asset)
    db_session.commit()

    income = db_session.scalars(select(Income)).one()
    assert income.record_date == date(2025, 7, 18)
    assert income.pay_date == date(2025, 8, 1)


def test_sync_is_idempotent_and_recalculates_after_backdated_buy(
    db_session: Session,
    fixed_today: None,
) -> None:
    asset = make_asset(db_session)
    buy(db_session, asset, quantity=20, trade_date=date(2025, 1, 10))
    source = _source()

    dividend_service.sync_dividends(db_session, source, asset)
    db_session.commit()
    buy(db_session, asset, quantity=5, trade_date=date(2025, 6, 1))
    stats = dividend_service.sync_dividends(db_session, source, asset)
    db_session.commit()

    assert stats.updated == 1
    incomes = db_session.scalars(select(Income)).all()
    assert len(incomes) == 1
    assert incomes[0].quantity == 25
    assert incomes[0].amount_total_kopecks == 87_100
    assert source.calls == ["SBER", "SBER"]


def test_sync_removes_source_dividend_when_position_disappears(
    db_session: Session,
    fixed_today: None,
) -> None:
    asset = make_asset(db_session)
    purchase = buy(db_session, asset, quantity=20, trade_date=date(2025, 1, 10))
    source = _source()

    dividend_service.sync_dividends(db_session, source, asset)
    db_session.commit()
    db_session.delete(purchase)
    db_session.commit()

    stats = dividend_service.sync_dividends(db_session, source, asset)
    db_session.commit()

    assert stats.updated == 0
    assert db_session.scalars(select(Income)).all() == []


def test_sync_does_not_duplicate_manual_dividend(
    db_session: Session,
    fixed_today: None,
) -> None:
    asset = make_asset(db_session)
    buy(db_session, asset, quantity=20, trade_date=date(2025, 1, 10))
    manual = make_paid(
        db_session,
        asset,
        quantity=20,
        total_kopecks=69_680,
        per_unit_micro=34_840_000,
        pay_date=RECORD_DATE,
    )
    manual.record_date = RECORD_DATE
    db_session.commit()
    source = _source()

    stats = dividend_service.sync_dividends(db_session, source, asset)
    db_session.commit()

    assert stats.updated == 0
    incomes = db_session.scalars(select(Income)).all()
    assert len(incomes) == 1
    assert incomes[0].source is DataSource.MANUAL


def test_sync_skips_future_and_foreign_currency(
    db_session: Session,
    fixed_today: None,
) -> None:
    asset = make_asset(db_session)
    buy(db_session, asset, quantity=20)
    source = _source(
        [
            _dividend(record_date=date(2026, 7, 18)),
            _dividend(currency="USD"),
        ]
    )

    stats = dividend_service.sync_dividends(db_session, source, asset)
    db_session.commit()

    assert stats.updated == 0
    assert db_session.scalars(select(Income)).all() == []


def test_sync_skips_zero_position_on_registry_date(
    db_session: Session,
    fixed_today: None,
) -> None:
    asset = make_asset(db_session)
    buy(db_session, asset, quantity=20, trade_date=date(2025, 8, 1))
    source = _source()

    stats = dividend_service.sync_dividends(db_session, source, asset)
    db_session.commit()

    assert stats.updated == 0
    assert db_session.scalars(select(Income)).all() == []


def test_sync_all_collects_errors_and_continues(
    db_session: Session,
    fixed_today: None,
) -> None:
    good = make_asset(db_session, secid="SBER")
    bad = make_asset(db_session, secid="GAZP")
    buy(db_session, good, quantity=20, trade_date=date(2025, 1, 10))
    buy(db_session, bad, quantity=10, trade_date=date(2025, 1, 10))
    source = FakeSource(
        {
            "SBER": [_dividend()],
            "GAZP": TradeAlmanacUnavailable("Сервис TradeAlmanac недоступен"),
        }
    )

    result = dividend_service.sync_all_dividends(db_session, source)

    assert result.assets == 2
    assert result.updated == 1
    assert result.failed == 1
    assert result.total_kopecks == 69_680
    assert [(item.asset_id, item.secid) for item in result.errors] == [(bad.id, "GAZP")]
    assert result.errors[0].error == "Сервис TradeAlmanac недоступен"
    assert len(db_session.scalars(select(Income)).all()) == 1


def test_sync_all_unknown_asset_and_bond(db_session: Session) -> None:
    bond = make_asset(db_session, asset_type=AssetType.BOND, secid="SU26238RMFS4")
    source = FakeSource({})

    with pytest.raises(Exception) as unknown:
        dividend_service.sync_all_dividends(db_session, source, asset_id=999)
    with pytest.raises(Exception) as bonds:
        dividend_service.sync_all_dividends(db_session, source, asset_id=bond.id)

    assert unknown.value.code == "ASSET_NOT_FOUND"
    assert bonds.value.code == "BAD_REQUEST"
