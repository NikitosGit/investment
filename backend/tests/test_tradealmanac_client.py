"""TradeAlmanac client and mapper tests backed by respx."""

from collections.abc import Callable, Generator
from datetime import date
from typing import Any

import httpx
import pytest
import respx

from app.providers.tradealmanac import mapper
from app.providers.tradealmanac.client import TradeAlmanacClient
from app.providers.tradealmanac.errors import (
    TradeAlmanacNotConfigured,
    TradeAlmanacUnauthorized,
    TradeAlmanacUnavailable,
)

BASE_URL = "https://tradealmanac.com/api/public/v1"


@pytest.fixture
def make_client() -> Generator[Callable[..., TradeAlmanacClient], None, None]:
    created: list[TradeAlmanacClient] = []

    def _make(**overrides: Any) -> TradeAlmanacClient:
        options: dict[str, Any] = {
            "api_key": "afk_test",
            "retries": 0,
            "wait_initial": 0,
            "wait_max": 0,
        }
        options.update(overrides)
        instance = TradeAlmanacClient(BASE_URL, **options)
        created.append(instance)
        return instance

    yield _make
    for instance in created:
        instance.close()


@respx.mock
def test_get_dividends_sends_bearer_and_parses_paid_events(
    make_client: Callable[..., TradeAlmanacClient], load_fixture: Any
) -> None:
    route = respx.get(f"{BASE_URL}/dividends/SBER").mock(
        return_value=httpx.Response(200, json=load_fixture("tradealmanac", "dividends_sber.json"))
    )

    dividends = make_client().get_dividends("SBER")

    assert [item.record_date for item in dividends] == [
        date(2024, 7, 11),
        date(2025, 7, 18),
        date(2026, 7, 20),
    ]
    assert dividends[1].amount_per_unit_micro == 34_840_000
    assert dividends[1].payment_date is None
    assert dividends[0].payment_date == date(2024, 7, 31)
    assert route.calls.last.request.headers["authorization"] == "Bearer afk_test"


@respx.mock
def test_get_dividends_returns_empty_on_404(
    make_client: Callable[..., TradeAlmanacClient],
) -> None:
    respx.get(f"{BASE_URL}/dividends/UNKNOWN").mock(return_value=httpx.Response(404))

    assert make_client().get_dividends("UNKNOWN") == []


def test_get_dividends_requires_key(make_client: Callable[..., TradeAlmanacClient]) -> None:
    with pytest.raises(TradeAlmanacNotConfigured):
        make_client(api_key="").get_dividends("SBER")


@respx.mock
def test_get_dividends_reports_unauthorized(
    make_client: Callable[..., TradeAlmanacClient],
) -> None:
    respx.get(f"{BASE_URL}/dividends/SBER").mock(return_value=httpx.Response(401))

    with pytest.raises(TradeAlmanacUnauthorized):
        make_client().get_dividends("SBER")


@respx.mock
def test_get_dividends_retries_server_error_then_succeeds(
    make_client: Callable[..., TradeAlmanacClient], load_fixture: Any
) -> None:
    route = respx.get(f"{BASE_URL}/dividends/SBER").mock(
        side_effect=[
            httpx.Response(503),
            httpx.Response(200, json=load_fixture("tradealmanac", "dividends_sber.json")),
        ]
    )

    dividends = make_client(retries=1).get_dividends("SBER")

    assert dividends
    assert len(route.calls) == 2


@respx.mock
def test_get_dividends_reports_unavailable_after_retries(
    make_client: Callable[..., TradeAlmanacClient],
) -> None:
    route = respx.get(f"{BASE_URL}/dividends/SBER").mock(return_value=httpx.Response(500))

    with pytest.raises(TradeAlmanacUnavailable):
        make_client(retries=1).get_dividends("SBER")

    assert len(route.calls) == 2


@respx.mock
def test_get_dividends_reports_invalid_json(
    make_client: Callable[..., TradeAlmanacClient],
) -> None:
    respx.get(f"{BASE_URL}/dividends/SBER").mock(
        return_value=httpx.Response(200, text="<html>bad</html>")
    )

    with pytest.raises(TradeAlmanacUnavailable):
        make_client().get_dividends("SBER")


def test_mapper_skips_non_paid_and_duplicate_rows() -> None:
    payload = {
        "data": {
            "events": [
                {
                    "ticker": "SBER",
                    "record_date": "2025-07-18",
                    "amount": "34.84",
                    "currency": "SUR",
                    "status": "paid",
                },
                {
                    "ticker": "SBER",
                    "record_date": "2025-07-18",
                    "amount": "35.00",
                    "currency": "RUB",
                    "status": "paid",
                },
                {
                    "ticker": "SBER",
                    "record_date": "2025-08-01",
                    "amount": "10",
                    "currency": "RUB",
                    "status": "announced",
                },
                {
                    "ticker": "SBER",
                    "record_date": "not-a-date",
                    "amount": "10",
                    "currency": "RUB",
                    "status": "paid",
                },
            ]
        }
    }

    dividends = mapper.parse_dividends(payload, ticker="SBER")

    assert len(dividends) == 1
    assert dividends[0].record_date == date(2025, 7, 18)
    assert dividends[0].amount_per_unit_micro == 35_000_000
    assert dividends[0].currency == "RUB"


def test_mapper_reports_unexpected_payload() -> None:
    with pytest.raises(TradeAlmanacUnavailable):
        mapper.parse_dividends({"data": []}, ticker="SBER")
