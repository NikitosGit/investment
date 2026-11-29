"""Dividend synchronization API tests with an in-memory source."""

from datetime import date

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.providers.dividends import DividendInfo
from app.providers.tradealmanac.errors import TradeAlmanacUnavailable

from income_api_helpers import api_asset, api_buy  # isort: skip

RECORD_DATE = date(2026, 1, 10)


class FakeSource:
    def __init__(self, values: dict[str, list[DividendInfo] | Exception]) -> None:
        self.values = values

    def get_dividends(self, secid: str) -> list[DividendInfo]:
        value = self.values.get(secid, [])
        if isinstance(value, Exception):
            raise value
        return value


def _dividend(value: str = "10.00") -> DividendInfo:
    return DividendInfo(
        secid="SBER",
        record_date=RECORD_DATE,
        amount_per_unit_micro=int(float(value) * 1_000_000),
        currency="RUB",
    )


def test_sync_endpoint_creates_paid_dividend(client: TestClient, db_session: Session) -> None:
    asset = api_asset(db_session)
    api_buy(db_session, asset, quantity=20)
    client.app.state.tradealmanac = FakeSource({"SBER": [_dividend()]})  # type: ignore[attr-defined]

    response = client.post("/api/income/dividends/sync")

    assert response.status_code == 200
    assert response.json() == {
        "assets": 1,
        "updated": 1,
        "failed": 0,
        "amount_total": "200.00",
        "errors": [],
    }

    body = client.get("/api/income", params={"status": "PAID", "kind": "DIVIDEND"}).json()
    assert len(body["items"]) == 1
    item = body["items"][0]
    assert item["asset_secid"] == "SBER"
    assert item["source"] == "MOEX"
    assert item["quantity"] == 20
    assert item["amount_per_unit"] == "10.000000"
    assert item["amount_total"] == "200.00"
    assert item["record_date"] == "2026-01-10"
    assert item["pay_date"] == "2026-01-10"
    assert body["totals"]["dividends_paid"] == "200.00"


def test_sync_endpoint_filters_by_asset_and_reports_errors(
    client: TestClient, db_session: Session
) -> None:
    first = api_asset(db_session)
    second = api_asset(db_session, secid="GAZP")
    api_buy(db_session, first, quantity=20)
    api_buy(db_session, second, quantity=10)
    client.app.state.tradealmanac = FakeSource(  # type: ignore[attr-defined]
        {
            "SBER": [_dividend()],
            "GAZP": TradeAlmanacUnavailable("Сервис TradeAlmanac недоступен"),
        }
    )

    first_only = client.post("/api/income/dividends/sync", params={"asset_id": first.id})
    both = client.post("/api/income/dividends/sync")

    assert first_only.status_code == 200
    assert first_only.json()["assets"] == 1
    assert first_only.json()["failed"] == 0
    assert both.status_code == 200
    assert both.json()["assets"] == 2
    assert both.json()["failed"] == 1
    assert both.json()["errors"] == [
        {"asset_id": second.id, "secid": "GAZP", "error": "Сервис TradeAlmanac недоступен"}
    ]


def test_sync_endpoint_unknown_asset(client: TestClient) -> None:
    response = client.post("/api/income/dividends/sync", params={"asset_id": 999})

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "ASSET_NOT_FOUND"
