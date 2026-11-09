"""TradeAlmanac adapter and mapper tests.

The upstream ``tradealmanac`` package owns HTTP; tests inject its client
interface so no network is touched.
"""

from datetime import date
from typing import Any

import pytest
from tradealmanac import TradeAlmanacError

from app.providers.tradealmanac import mapper
from app.providers.tradealmanac.client import TradeAlmanacClient
from app.providers.tradealmanac.errors import (
    TradeAlmanacNotConfigured,
    TradeAlmanacUnauthorized,
    TradeAlmanacUnavailable,
)

BASE_URL = "https://tradealmanac.com/api/public/v1"


class FakeApi:
    """Minimal stand-in for ``tradealmanac.TradeAlmanac``."""

    def __init__(self, *results: Any) -> None:
        self.results = list(results)
        self.calls = 0

    def dividends_by_ticker(self, ticker: str) -> dict[str, Any]:
        self.calls += 1
        result = self.results.pop(0) if len(self.results) > 1 else self.results[0]
        if isinstance(result, Exception):
            raise result
        return result


def _client(
    api: FakeApi | None = None,
    *,
    api_key: str = "afk_test",
    retries: int = 0,
) -> TradeAlmanacClient:
    return TradeAlmanacClient(
        BASE_URL,
        api_key=api_key,
        retries=retries,
        wait_initial=0,
        wait_max=0,
        api=api,
    )


def test_get_dividends_parses_paid_events(load_fixture: Any) -> None:
    api = FakeApi(load_fixture("tradealmanac", "dividends_sber.json"))

    dividends = _client(api).get_dividends("SBER")

    assert [item.record_date for item in dividends] == [
        date(2024, 7, 11),
        date(2025, 7, 18),
        date(2026, 7, 20),
    ]
    assert dividends[1].amount_per_unit_micro == 34_840_000
    assert dividends[1].payment_date is None
    assert dividends[0].payment_date == date(2024, 7, 31)
    assert api.calls == 1


def test_get_dividends_requires_key() -> None:
    with pytest.raises(TradeAlmanacNotConfigured):
        _client(api_key="").get_dividends("SBER")


def test_get_dividends_returns_empty_on_404() -> None:
    api = FakeApi(TradeAlmanacError(404, {"detail": "not found"}))

    assert _client(api).get_dividends("UNKNOWN") == []


def test_get_dividends_reports_unauthorized() -> None:
    api = FakeApi(TradeAlmanacError(401, {"detail": "bad key"}))

    with pytest.raises(TradeAlmanacUnauthorized):
        _client(api).get_dividends("SBER")


def test_get_dividends_retries_server_error_then_succeeds(load_fixture: Any) -> None:
    api = FakeApi(
        TradeAlmanacError(503, {"detail": "temporary"}),
        load_fixture("tradealmanac", "dividends_sber.json"),
    )

    dividends = _client(api, retries=1).get_dividends("SBER")

    assert dividends
    assert api.calls == 2


def test_get_dividends_reports_unavailable_after_retries() -> None:
    api = FakeApi(TradeAlmanacError(500, {"detail": "boom"}))

    with pytest.raises(TradeAlmanacUnavailable):
        _client(api, retries=1).get_dividends("SBER")

    assert api.calls == 2


def test_get_dividends_maps_network_error() -> None:
    api = FakeApi(OSError("network is down"))

    with pytest.raises(TradeAlmanacUnavailable):
        _client(api).get_dividends("SBER")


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
