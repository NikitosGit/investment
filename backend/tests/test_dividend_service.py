"""Dividend synchronization tests backed by respx; no real network."""

from collections.abc import Callable, Iterator
from datetime import date
from typing import Any

import httpx
import pytest
import respx
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.enums import AssetType, DataSource, IncomeKind, IncomeStatus, OperationType, PriceType
from app.db.models.asset import Asset
from app.db.models.income import Income
from app.db.models.operation import Operation
from app.providers.tradealmanac.client import TradeAlmanacClient
from app.services import dividend_service, portfolio_service

from income_helpers import buy, make_asset, make_paid  # isort: skip

BASE_URL = "https://tradealmanac.com/api/public/v1"
TODAY = date(2026, 6, 15)
RECORD_DATE = date(2025, 7, 18)


@pytest.fixture
def fixed_today(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(dividend_service, "today_local", lambda: TODAY)


@pytest.fixture
def dividend_client() -> Iterator[TradeAlmanacClient]:
    with TradeAlmanacClient(BASE_URL, api_key="afk_test", retries=0) as client:
        yield client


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


def _mock_dividends() -> Any:
    return respx.get(f"{BASE_URL}/dividends/SBER").mock(
        return_value=httpx.Response(200, json=_dividends_payload())
    )


def _dividends_payload(**overrides: Any) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "data": {
            "events": [
                {
                    "ticker": "SBER",
                    "record_date": "2025-07-18",
                    "payment_date": None,
                    "amount": "34.84",
                    "currency": "RUB",
                    "status": "paid",
                }
            ]
        }
    }
    payload.update(overrides)
    return payload


@respx.mock
def test_sync_uses_position_on_registry_close_date(
    db_session: Session,
    dividend_client: TradeAlmanacClient,
    fixed_today: None,
    load_fixture: Callable[..., Any],
) -> None:
    asset = make_asset(db_session)
    buy(db_session, asset, quantity=20, trade_date=date(2025, 1, 10))
    # A sale after the registry close date must not reduce the dividend.
    sell(db_session, asset, quantity=5, trade_date=date(2025, 8, 1))
    respx.get(f"{BASE_URL}/dividends/SBER").mock(
        return_value=httpx.Response(200, json=load_fixture("tradealmanac", "dividends_sber.json"))
    )

    stats = dividend_service.sync_dividends(db_session, dividend_client, asset)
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


@respx.mock
def test_sync_uses_payment_date_when_provider_returns_it(
    db_session: Session,
    dividend_client: TradeAlmanacClient,
    fixed_today: None,
) -> None:
    asset = make_asset(db_session)
    buy(db_session, asset, quantity=20, trade_date=date(2025, 1, 10))
    respx.get(f"{BASE_URL}/dividends/SBER").mock(
        return_value=httpx.Response(
            200,
            json=_dividends_payload(
                data={
                    "events": [
                        {
                            "ticker": "SBER",
                            "record_date": "2025-07-18",
                            "payment_date": "2025-08-01",
                            "amount": "34.84",
                            "currency": "RUB",
                            "status": "paid",
                        }
                    ]
                }
            ),
        )
    )

    dividend_service.sync_dividends(db_session, dividend_client, asset)
    db_session.commit()

    income = db_session.scalars(select(Income)).one()
    assert income.record_date == date(2025, 7, 18)
    assert income.pay_date == date(2025, 8, 1)


@respx.mock
def test_sync_is_idempotent_and_recalculates_after_backdated_buy(
    db_session: Session,
    dividend_client: TradeAlmanacClient,
    fixed_today: None,
) -> None:
    asset = make_asset(db_session)
    buy(db_session, asset, quantity=20, trade_date=date(2025, 1, 10))
    route = _mock_dividends()

    dividend_service.sync_dividends(db_session, dividend_client, asset)
    db_session.commit()
    buy(db_session, asset, quantity=5, trade_date=date(2025, 6, 1))
    stats = dividend_service.sync_dividends(db_session, dividend_client, asset)
    db_session.commit()

    assert stats.updated == 1
    incomes = db_session.scalars(select(Income)).all()
    assert len(incomes) == 1
    assert incomes[0].quantity == 25
    assert incomes[0].amount_total_kopecks == 87_100
    assert len(route.calls) == 2


@respx.mock
def test_sync_removes_source_dividend_when_position_disappears(
    db_session: Session,
    dividend_client: TradeAlmanacClient,
    fixed_today: None,
) -> None:
    asset = make_asset(db_session)
    purchase = buy(db_session, asset, quantity=20, trade_date=date(2025, 1, 10))
    _mock_dividends()

    dividend_service.sync_dividends(db_session, dividend_client, asset)
    db_session.commit()
    db_session.delete(purchase)
    db_session.commit()

    stats = dividend_service.sync_dividends(db_session, dividend_client, asset)
    db_session.commit()

    assert stats.updated == 0
    assert db_session.scalars(select(Income)).all() == []


@respx.mock
def test_sync_does_not_duplicate_manual_dividend(
    db_session: Session,
    dividend_client: TradeAlmanacClient,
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
    _mock_dividends()

    stats = dividend_service.sync_dividends(db_session, dividend_client, asset)
    db_session.commit()

    assert stats.updated == 0
    incomes = db_session.scalars(select(Income)).all()
    assert len(incomes) == 1
    assert incomes[0].source is DataSource.MANUAL


@respx.mock
def test_sync_skips_future_and_foreign_currency(
    db_session: Session,
    dividend_client: TradeAlmanacClient,
    fixed_today: None,
) -> None:
    asset = make_asset(db_session)
    buy(db_session, asset, quantity=20)
    respx.get(f"{BASE_URL}/dividends/SBER").mock(
        return_value=httpx.Response(
            200,
            json=_dividends_payload(
                data={
                    "events": [
                        {
                            "ticker": "SBER",
                            "record_date": "2026-07-18",
                            "amount": "34.84",
                            "currency": "RUB",
                            "status": "paid",
                        },
                        {
                            "ticker": "SBER",
                            "record_date": "2025-07-18",
                            "amount": "34.84",
                            "currency": "USD",
                            "status": "paid",
                        },
                    ]
                }
            ),
        )
    )

    stats = dividend_service.sync_dividends(db_session, dividend_client, asset)
    db_session.commit()

    assert stats.updated == 0
    assert db_session.scalars(select(Income)).all() == []


@respx.mock
def test_sync_skips_non_paid_events(
    db_session: Session,
    dividend_client: TradeAlmanacClient,
    fixed_today: None,
) -> None:
    asset = make_asset(db_session)
    buy(db_session, asset, quantity=20, trade_date=date(2025, 1, 10))
    respx.get(f"{BASE_URL}/dividends/SBER").mock(
        return_value=httpx.Response(
            200,
            json=_dividends_payload(
                data={
                    "events": [
                        {
                            "ticker": "SBER",
                            "record_date": "2025-07-18",
                            "amount": "34.84",
                            "currency": "RUB",
                            "status": "announced",
                        }
                    ]
                }
            ),
        )
    )

    stats = dividend_service.sync_dividends(db_session, dividend_client, asset)
    db_session.commit()

    assert stats.updated == 0
    assert db_session.scalars(select(Income)).all() == []


@respx.mock
def test_sync_skips_zero_position_on_registry_date(
    db_session: Session,
    dividend_client: TradeAlmanacClient,
    fixed_today: None,
) -> None:
    asset = make_asset(db_session)
    buy(db_session, asset, quantity=20, trade_date=date(2025, 8, 1))
    _mock_dividends()

    stats = dividend_service.sync_dividends(db_session, dividend_client, asset)
    db_session.commit()

    assert stats.updated == 0
    assert db_session.scalars(select(Income)).all() == []


@respx.mock
def test_sync_all_collects_errors_and_continues(
    db_session: Session,
    dividend_client: TradeAlmanacClient,
    fixed_today: None,
) -> None:
    good = make_asset(db_session, secid="SBER")
    bad = make_asset(db_session, secid="GAZP")
    buy(db_session, good, quantity=20, trade_date=date(2025, 1, 10))
    buy(db_session, bad, quantity=10, trade_date=date(2025, 1, 10))
    respx.get(f"{BASE_URL}/dividends/SBER").mock(
        return_value=httpx.Response(200, json=_dividends_payload())
    )
    respx.get(f"{BASE_URL}/dividends/GAZP").mock(return_value=httpx.Response(500))

    result = dividend_service.sync_all_dividends(db_session, dividend_client)

    assert result.assets == 2
    assert result.updated == 1
    assert result.failed == 1
    assert result.total_kopecks == 69_680
    assert [(item.asset_id, item.secid) for item in result.errors] == [(bad.id, "GAZP")]
    assert len(db_session.scalars(select(Income)).all()) == 1


def test_sync_all_unknown_asset_and_bond(
    db_session: Session, dividend_client: TradeAlmanacClient
) -> None:
    bond = make_asset(db_session, asset_type=AssetType.BOND, secid="SU26238RMFS4")

    with pytest.raises(Exception) as unknown:
        dividend_service.sync_all_dividends(db_session, dividend_client, asset_id=999)
    with pytest.raises(Exception) as bonds:
        dividend_service.sync_all_dividends(db_session, dividend_client, asset_id=bond.id)

    assert unknown.value.code == "ASSET_NOT_FOUND"
    assert bonds.value.code == "BAD_REQUEST"
