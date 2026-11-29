"""Bulk manual expected dividends: API, service, totals and rollback."""

from datetime import date
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.enums import AssetType, DataSource, IncomeKind, IncomeStatus
from app.core.errors import AppError, ErrorCode
from app.db.models.income import Income
from app.providers.dividends import DividendInfo
from app.services import dividend_service, income_service

from income_api_helpers import api_asset, api_buy, api_income  # isort: skip

TODAY = date(2026, 6, 15)
YEAR = 2026


@pytest.fixture(autouse=True)
def fixed_today(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(income_service, "today_local", lambda: TODAY)
    monkeypatch.setattr(dividend_service, "today_local", lambda: TODAY)


def _item(
    asset_id: int,
    *,
    amount: str = "30.42",
    pay_date: str | None = None,
    record_date: str | None = None,
    note: str | None = None,
) -> dict:
    item: dict = {"asset_id": asset_id, "amount_per_unit": amount}
    if pay_date is not None:
        item["pay_date"] = pay_date
    if record_date is not None:
        item["record_date"] = record_date
    if note is not None:
        item["note"] = note
    return item


def _payload(*items: dict, year: int = YEAR) -> dict:
    return {"year": year, "items": list(items)}


def _expected_dividend(client: TestClient, *items: dict, year: int = YEAR) -> dict:
    response = client.post("/api/income/expected-dividends", json=_payload(*items, year=year))
    assert response.status_code == 201, response.text
    return response.json()


def _by_asset(body: dict) -> dict[int, dict]:
    return {item["asset_id"]: item for item in body["items"]}


def test_bulk_creates_expected_dividends_for_two_stocks(
    client: TestClient, db_session: Session
) -> None:
    first = api_asset(db_session, secid="SBER")
    second = api_asset(db_session, secid="GAZP")
    api_buy(db_session, first, quantity=20)
    api_buy(db_session, second, quantity=3)

    body = _expected_dividend(
        client,
        _item(first.id, amount="30.42", note="Прогноз совета директоров"),
        _item(second.id, amount="100.00", pay_date="2026-07-01"),
    )

    assert body["created"] == 2
    assert body["updated"] == 0
    assert body["skipped"] == 0
    assert body["warnings"] == []
    assert len(body["items"]) == 2
    items = _by_asset(body)

    first_item = items[first.id]
    assert first_item["kind"] == "DIVIDEND"
    assert first_item["status"] == "EXPECTED"
    assert first_item["source"] == "MANUAL"
    assert first_item["amount_per_unit"] == "30.420000"
    assert first_item["quantity"] == 20
    assert first_item["amount_total"] == "608.40"
    assert first_item["pay_date"] == "2026-12-31"
    assert first_item["record_date"] == "2026-12-31"
    assert first_item["note"] == "Прогноз совета директоров"

    second_item = items[second.id]
    assert second_item["amount_total"] == "300.00"
    assert second_item["pay_date"] == "2026-07-01"
    assert second_item["record_date"] == "2026-07-01"
    assert second_item["is_overdue"] is False

    # 20 * 30.42 + 3 * 100.00.
    assert body["totals"] == {
        "dividends_paid": "0.00",
        "coupons_paid": "0.00",
        "expected_coupons": "0.00",
        "expected_dividends": "908.40",
    }

    db_session.rollback()
    stored = {income.external_id: income for income in db_session.scalars(select(Income)).all()}
    assert set(stored) == {
        f"manual:expected-dividend:{first.id}:{YEAR}",
        f"manual:expected-dividend:{second.id}:{YEAR}",
    }
    for income in stored.values():
        assert income.kind is IncomeKind.DIVIDEND
        assert income.status is IncomeStatus.EXPECTED
        assert income.source is DataSource.MANUAL
        assert income.quantity is None
        assert income.amount_total_kopecks is None
        assert income.currency == "RUB"


def test_repeated_bulk_updates_the_same_row(client: TestClient, db_session: Session) -> None:
    stock = api_asset(db_session)
    api_buy(db_session, stock, quantity=20)

    first = _expected_dividend(client, _item(stock.id, amount="30.42", note="Черновик"))
    second = _expected_dividend(
        client, _item(stock.id, amount="42.00", pay_date="2026-09-15", note="Уточнено")
    )

    assert first["created"] == 1
    assert second["created"] == 0
    assert second["updated"] == 1
    assert second["skipped"] == 0
    assert second["items"][0]["id"] == first["items"][0]["id"]
    assert second["items"][0]["amount_per_unit"] == "42.000000"
    assert second["items"][0]["amount_total"] == "840.00"
    assert second["items"][0]["pay_date"] == "2026-09-15"
    assert second["items"][0]["note"] == "Уточнено"
    assert second["totals"]["expected_dividends"] == "840.00"

    db_session.rollback()
    assert db_session.scalar(select(func.count()).select_from(Income)) == 1


def test_repeated_bulk_with_the_same_amount_is_still_an_update(
    client: TestClient, db_session: Session
) -> None:
    stock = api_asset(db_session)
    api_buy(db_session, stock)

    _expected_dividend(client, _item(stock.id))
    body = _expected_dividend(client, _item(stock.id))

    assert body["created"] == 0
    assert body["updated"] == 1
    db_session.rollback()
    assert db_session.scalar(select(func.count()).select_from(Income)) == 1


def test_amount_per_unit_keeps_six_decimals_on_repeated_save(
    client: TestClient, db_session: Session
) -> None:
    stock = api_asset(db_session)
    api_buy(db_session, stock, quantity=100_000)

    body = _expected_dividend(client, _item(stock.id, amount="30.420001"))

    item = body["items"][0]
    assert item["amount_per_unit"] == "30.420001"
    assert item["amount_total"] == "3042000.10"

    # The bulk dialog re-sends the value returned by the API.
    again = _expected_dividend(client, _item(stock.id, amount=item["amount_per_unit"]))

    assert again["updated"] == 1
    assert again["items"][0]["amount_per_unit"] == "30.420001"
    assert again["totals"]["expected_dividends"] == "3042000.10"


def test_paid_dividend_of_the_same_year_is_not_overwritten(
    client: TestClient, db_session: Session
) -> None:
    stock = api_asset(db_session)
    api_buy(db_session, stock)
    paid = api_income(
        db_session,
        stock,
        status=IncomeStatus.PAID,
        pay_date=date(2026, 7, 15),
        quantity=20,
        total_kopecks=60_000,
        per_unit_micro=30_000_000,
    )

    body = _expected_dividend(client, _item(stock.id, amount="99.99"))

    assert body["created"] == 0
    assert body["updated"] == 0
    assert body["skipped"] == 1
    assert body["items"] == []
    assert len(body["warnings"]) == 1
    assert "уже выплачен" in body["warnings"][0]
    assert body["totals"]["expected_dividends"] == "0.00"

    db_session.rollback()
    rows = db_session.scalars(select(Income)).all()
    assert [row.id for row in rows] == [paid.id]
    assert rows[0].amount_total_kopecks == 60_000
    assert rows[0].status is IncomeStatus.PAID


def test_mark_paid_then_bulk_skips_the_year(client: TestClient, db_session: Session) -> None:
    stock = api_asset(db_session)
    api_buy(db_session, stock, quantity=20)
    created = _expected_dividend(client, _item(stock.id, amount="30.42"))
    income_id = created["items"][0]["id"]

    paid = client.post(f"/api/income/{income_id}/mark-paid", json={})

    assert paid.status_code == 200
    paid_body = paid.json()
    assert paid_body["status"] == "PAID"
    assert paid_body["quantity"] == 20
    assert paid_body["amount_total"] == "608.40"
    assert paid_body["pay_date"] == "2026-12-31"
    assert paid_body["source"] == "MANUAL"

    totals = client.get("/api/income").json()["totals"]
    assert totals["expected_dividends"] == "0.00"
    assert totals["dividends_paid"] == "608.40"

    again = _expected_dividend(client, _item(stock.id, amount="50.00"))

    assert again["created"] == 0
    assert again["updated"] == 0
    assert again["skipped"] == 1
    assert again["warnings"]
    db_session.rollback()
    (stored,) = db_session.scalars(select(Income)).all()
    assert stored.status is IncomeStatus.PAID
    assert stored.amount_total_kopecks == 60_840
    assert stored.external_id == f"manual:expected-dividend:{stock.id}:{YEAR}"


def test_expected_totals_follow_the_current_quantity(
    client: TestClient, db_session: Session
) -> None:
    stock = api_asset(db_session)
    api_buy(db_session, stock, quantity=20)
    body = _expected_dividend(client, _item(stock.id, amount="30.42"))
    assert body["totals"]["expected_dividends"] == "608.40"

    api_buy(db_session, stock, quantity=5)

    listed = client.get("/api/income", params={"status": "EXPECTED", "kind": "DIVIDEND"}).json()
    assert listed["totals"]["expected_dividends"] == "760.50"
    assert listed["items"][0]["quantity"] == 25
    assert listed["items"][0]["amount_total"] == "760.50"


def test_list_filters_expected_dividends(client: TestClient, db_session: Session) -> None:
    first = api_asset(db_session, secid="SBER")
    second = api_asset(db_session, secid="GAZP")
    api_buy(db_session, first)
    api_buy(db_session, second)
    _expected_dividend(
        client,
        _item(first.id, amount="10.00"),
        _item(second.id, amount="20.00"),
    )

    response = client.get("/api/income", params={"status": "EXPECTED", "kind": "DIVIDEND"})

    assert response.status_code == 200
    body = response.json()
    assert len(body["items"]) == 2
    assert {item["asset_id"] for item in body["items"]} == {first.id, second.id}
    assert all(item["kind"] == "DIVIDEND" for item in body["items"])
    assert all(item["status"] == "EXPECTED" for item in body["items"])


def test_dashboard_totals_include_expected_dividends(
    client: TestClient, db_session: Session
) -> None:
    stock = api_asset(db_session)
    api_buy(db_session, stock, quantity=20)
    _expected_dividend(client, _item(stock.id, amount="30.42"))

    body = client.get("/api/dashboard").json()

    assert body["totals"]["expected_dividends"] == "608.40"
    assert body["totals"]["expected_coupons"] == "0.00"


def test_paid_coupons_are_not_touched(client: TestClient, db_session: Session) -> None:
    stock = api_asset(db_session, secid="SBER")
    bond = api_asset(db_session, asset_type=AssetType.BOND, secid="SU26238RMFS4")
    api_buy(db_session, stock)
    api_buy(db_session, bond, quantity=15)
    coupon = api_income(
        db_session,
        bond,
        kind=IncomeKind.COUPON,
        status=IncomeStatus.EXPECTED,
        quantity=None,
        total_kopecks=None,
        per_unit_micro=35_400_000,
        pay_date=date(2026, 12, 1),
    )

    body = _expected_dividend(client, _item(stock.id))

    assert body["created"] == 1
    assert body["totals"]["expected_coupons"] == "531.00"
    db_session.rollback()
    db_session.refresh(coupon)
    assert coupon.status is IncomeStatus.EXPECTED
    assert coupon.amount_per_unit_micro == 35_400_000
    assert coupon.pay_date == date(2026, 12, 1)


@pytest.mark.parametrize(
    ("payload", "status_code", "code"),
    [
        (_payload(_item(1), year=1999), 400, "BAD_REQUEST"),
        (_payload(_item(1), year=2029), 400, "BAD_REQUEST"),
        (_payload(_item(1, pay_date="2027-01-01")), 400, "BAD_REQUEST"),
        (_payload(_item(1, pay_date="2025-12-31")), 400, "BAD_REQUEST"),
        (_payload(_item(1, record_date="2027-01-01")), 400, "BAD_REQUEST"),
        (_payload(_item(1, record_date="2025-12-31")), 400, "BAD_REQUEST"),
    ],
)
def test_year_and_pay_date_validation(
    client: TestClient,
    db_session: Session,
    payload: dict,
    status_code: int,
    code: str,
) -> None:
    stock = api_asset(db_session)
    payload["items"] = [{**item, "asset_id": stock.id} for item in payload["items"]]

    response = client.post("/api/income/expected-dividends", json=payload)

    assert response.status_code == status_code
    assert response.json()["error"]["code"] == code


def test_non_stock_asset_is_rejected(client: TestClient, db_session: Session) -> None:
    bond = api_asset(db_session, asset_type=AssetType.BOND, secid="SU26238RMFS4")

    response = client.post("/api/income/expected-dividends", json=_payload(_item(bond.id)))

    assert response.status_code == 400
    body = response.json()
    assert body["error"]["code"] == "BAD_REQUEST"
    assert bond.id in body["error"]["details"]["asset_ids"]


def test_unknown_asset_returns_404(client: TestClient, db_session: Session) -> None:
    stock = api_asset(db_session)

    response = client.post(
        "/api/income/expected-dividends", json=_payload(_item(stock.id), _item(999))
    )

    assert response.status_code == 404
    body = response.json()
    assert body["error"]["code"] == "ASSET_NOT_FOUND"
    assert body["error"]["details"]["asset_ids"] == [999]
    db_session.rollback()
    assert db_session.scalar(select(func.count()).select_from(Income)) == 0


def test_duplicate_asset_ids_are_rejected(client: TestClient, db_session: Session) -> None:
    stock = api_asset(db_session)

    response = client.post(
        "/api/income/expected-dividends",
        json=_payload(_item(stock.id, amount="10.00"), _item(stock.id, amount="20.00")),
    )

    assert response.status_code == 400
    body = response.json()
    assert body["error"]["code"] == "BAD_REQUEST"
    assert body["error"]["details"]["asset_ids"] == [stock.id]


@pytest.mark.parametrize("amount", ["0", "-1"])
def test_non_positive_amount_is_rejected(
    client: TestClient, db_session: Session, amount: str
) -> None:
    stock = api_asset(db_session)

    response = client.post(
        "/api/income/expected-dividends", json=_payload(_item(stock.id, amount=amount))
    )

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"


def test_failure_in_one_item_rolls_the_whole_batch_back(db_session: Session) -> None:
    first = api_asset(db_session, secid="SBER")
    second = api_asset(db_session, secid="GAZP")
    api_buy(db_session, first)
    api_buy(db_session, second)

    with pytest.raises(AppError) as error:
        income_service.upsert_expected_dividends(
            db_session,
            year=YEAR,
            items=[
                income_service.ExpectedDividendInput(
                    asset_id=first.id, amount_per_unit=Decimal("30.42")
                ),
                # Validated inside the transaction after the first row was added.
                income_service.ExpectedDividendInput(
                    asset_id=second.id, amount_per_unit=Decimal("0")
                ),
            ],
        )

    assert error.value.code == ErrorCode.BAD_REQUEST
    assert db_session.scalar(select(func.count()).select_from(Income)) == 0


def test_expected_changes_allow_pay_date_for_manual_dividend(
    client: TestClient, db_session: Session
) -> None:
    stock = api_asset(db_session)
    api_buy(db_session, stock)
    body = _expected_dividend(client, _item(stock.id, amount="30.42"))
    income_id = body["items"][0]["id"]

    response = client.patch(
        f"/api/income/{income_id}",
        json={
            "amount_per_unit": "35.00",
            "pay_date": "2026-10-01",
            "record_date": "2026-09-01",
            "note": "После собрания",
        },
    )

    assert response.status_code == 200
    updated = response.json()
    assert updated["amount_per_unit"] == "35.000000"
    assert updated["amount_total"] == "700.00"
    assert updated["pay_date"] == "2026-10-01"
    assert updated["record_date"] == "2026-09-01"
    assert updated["note"] == "После собрания"


def test_expected_changes_still_reject_computed_fields(
    client: TestClient, db_session: Session
) -> None:
    stock = api_asset(db_session)
    api_buy(db_session, stock)
    body = _expected_dividend(client, _item(stock.id))
    income_id = body["items"][0]["id"]

    response = client.patch(f"/api/income/{income_id}", json={"quantity": 5})

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "BAD_REQUEST"


def _sell(client: TestClient, asset_id: int, *, quantity: int = 20, trade_date: str) -> None:
    response = client.post(
        "/api/operations",
        json={
            "asset_id": asset_id,
            "type": "SELL",
            "trade_date": trade_date,
            "quantity": quantity,
            "price": "100.00",
            "price_type": "RUB",
        },
    )
    assert response.status_code == 201, response.text


def test_patch_cannot_move_pay_date_to_another_key_year(
    client: TestClient, db_session: Session
) -> None:
    stock = api_asset(db_session)
    api_buy(db_session, stock)
    body = _expected_dividend(client, _item(stock.id))
    income_id = body["items"][0]["id"]

    response = client.patch(f"/api/income/{income_id}", json={"pay_date": "2027-05-01"})

    assert response.status_code == 400
    error = response.json()["error"]
    assert error["code"] == "BAD_REQUEST"
    assert error["details"]["year"] == YEAR
    db_session.rollback()
    stored = db_session.get(Income, income_id)
    assert stored is not None
    assert stored.pay_date == date(2026, 12, 31)
    assert stored.status is IncomeStatus.EXPECTED

    same_year = client.patch(f"/api/income/{income_id}", json={"pay_date": "2026-11-01"})
    assert same_year.status_code == 200
    assert same_year.json()["pay_date"] == "2026-11-01"


def test_mark_paid_rejects_pay_date_outside_the_key_year(
    client: TestClient, db_session: Session
) -> None:
    stock = api_asset(db_session)
    api_buy(db_session, stock)
    body = _expected_dividend(client, _item(stock.id, amount="30.00"))
    income_id = body["items"][0]["id"]

    response = client.post(f"/api/income/{income_id}/mark-paid", json={"pay_date": "2027-01-10"})

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "BAD_REQUEST"
    db_session.rollback()
    stored = db_session.get(Income, income_id)
    assert stored is not None
    assert stored.status is IncomeStatus.EXPECTED


def test_record_date_year_is_locked_and_mark_paid_keeps_other_years(
    client: TestClient, db_session: Session
) -> None:
    stock = api_asset(db_session)
    api_buy(db_session, stock, quantity=20)
    current = _expected_dividend(client, _item(stock.id, amount="30.00"))
    future = _expected_dividend(client, _item(stock.id, amount="40.00"), year=2027)
    current_id = current["items"][0]["id"]
    future_id = future["items"][0]["id"]

    response = client.patch(f"/api/income/{current_id}", json={"record_date": "2027-01-05"})

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "BAD_REQUEST"
    db_session.rollback()
    stored_current = db_session.get(Income, current_id)
    assert stored_current is not None
    assert stored_current.record_date == date(2026, 12, 31)

    paid = client.post(f"/api/income/{current_id}/mark-paid", json={})

    assert paid.status_code == 200
    assert paid.json()["status"] == "PAID"
    db_session.rollback()
    rows = {row.id: row for row in db_session.scalars(select(Income)).all()}
    assert rows[current_id].status is IncomeStatus.PAID
    assert rows[future_id].status is IncomeStatus.EXPECTED
    assert rows[future_id].amount_per_unit_micro == 40_000_000
    totals = client.get("/api/income").json()["totals"]
    assert totals["dividends_paid"] == "600.00"
    assert totals["expected_dividends"] == "800.00"


def test_dividend_uses_quantity_on_record_date_after_a_later_sale(
    client: TestClient, db_session: Session
) -> None:
    stock = api_asset(db_session)
    api_buy(db_session, stock, quantity=20)
    body = _expected_dividend(
        client,
        _item(
            stock.id,
            amount="30.00",
            pay_date="2026-12-31",
            record_date="2026-05-01",
        ),
    )
    income_id = body["items"][0]["id"]
    assert body["items"][0]["quantity"] == 20
    assert body["items"][0]["amount_total"] == "600.00"

    # A sale after the registry close date must not reduce the entitlement.
    _sell(client, stock.id, quantity=20, trade_date="2026-06-01")

    listed = client.get("/api/income", params={"status": "EXPECTED", "kind": "DIVIDEND"}).json()
    assert listed["totals"]["expected_dividends"] == "600.00"
    assert listed["items"][0]["quantity"] == 20
    assert listed["items"][0]["amount_total"] == "600.00"

    paid = client.post(f"/api/income/{income_id}/mark-paid", json={})

    assert paid.status_code == 200
    assert paid.json()["quantity"] == 20
    assert paid.json()["amount_total"] == "600.00"


def test_expected_dividend_without_record_date_uses_current_quantity(
    client: TestClient, db_session: Session
) -> None:
    stock = api_asset(db_session)
    api_buy(db_session, stock, quantity=20)
    income = api_income(
        db_session,
        stock,
        kind=IncomeKind.DIVIDEND,
        status=IncomeStatus.EXPECTED,
        quantity=None,
        total_kopecks=None,
        per_unit_micro=30_000_000,
        pay_date=date(2026, 12, 31),
    )
    assert income.record_date is None
    api_buy(db_session, stock, quantity=5)

    listed = client.get("/api/income", params={"status": "EXPECTED", "kind": "DIVIDEND"}).json()

    assert listed["items"][0]["quantity"] == 25
    assert listed["items"][0]["amount_total"] == "750.00"


def test_manual_paid_dividend_removes_the_forecast(client: TestClient, db_session: Session) -> None:
    stock = api_asset(db_session)
    api_buy(db_session, stock, quantity=20)
    _expected_dividend(client, _item(stock.id, amount="30.00"))

    response = client.post(
        "/api/income",
        json={
            "asset_id": stock.id,
            "kind": "DIVIDEND",
            "amount_total": "600.00",
            "pay_date": "2026-07-15",
            "quantity": 20,
            "amount_per_unit": "30.00",
        },
    )

    assert response.status_code == 201
    db_session.rollback()
    rows = db_session.scalars(select(Income)).all()
    assert len(rows) == 1
    assert rows[0].status is IncomeStatus.PAID
    totals = client.get("/api/income").json()["totals"]
    assert totals["expected_dividends"] == "0.00"
    assert totals["dividends_paid"] == "600.00"


def test_totals_skip_a_forecast_when_a_paid_dividend_exists(
    client: TestClient, db_session: Session
) -> None:
    stock = api_asset(db_session)
    api_buy(db_session, stock, quantity=20)
    _expected_dividend(client, _item(stock.id, amount="30.00"))
    # Bypass the service-level cleanup to verify the totals guard itself.
    api_income(
        db_session,
        stock,
        status=IncomeStatus.PAID,
        quantity=20,
        total_kopecks=60_000,
        per_unit_micro=30_000_000,
        pay_date=date(2026, 7, 15),
    )

    totals = client.get("/api/income").json()["totals"]
    dashboard = client.get("/api/dashboard").json()["totals"]

    assert totals["expected_dividends"] == "0.00"
    assert totals["dividends_paid"] == "600.00"
    assert dashboard["expected_dividends"] == "0.00"
    assert dashboard["dividends_paid"] == "600.00"


def test_cross_year_paid_dividend_blocks_both_years(
    client: TestClient, db_session: Session
) -> None:
    stock = api_asset(db_session)
    api_buy(db_session, stock, quantity=20)
    paid = api_income(
        db_session,
        stock,
        status=IncomeStatus.PAID,
        quantity=20,
        total_kopecks=60_000,
        per_unit_micro=30_000_000,
        pay_date=date(2027, 1, 10),
    )
    # Registry close in December, payment in January of the next year.
    paid.record_date = date(2026, 12, 20)
    db_session.commit()

    next_year = _expected_dividend(client, _item(stock.id, amount="30.00"), year=2027)
    current_year = _expected_dividend(client, _item(stock.id, amount="30.00"), year=2026)

    assert next_year["created"] == 0
    assert next_year["updated"] == 0
    assert next_year["skipped"] == 1
    assert current_year["created"] == 0
    assert current_year["updated"] == 0
    assert current_year["skipped"] == 1
    assert next_year["totals"]["expected_dividends"] == "0.00"
    assert next_year["totals"]["dividends_paid"] == "600.00"
    assert client.get("/api/dashboard").json()["totals"]["expected_dividends"] == "0.00"
    db_session.rollback()
    rows = db_session.scalars(select(Income)).all()
    assert [row.id for row in rows] == [paid.id]


def test_bulk_removes_the_forecast_when_a_paid_dividend_appears(
    client: TestClient, db_session: Session
) -> None:
    stock = api_asset(db_session)
    api_buy(db_session, stock, quantity=20)
    _expected_dividend(client, _item(stock.id, amount="30.00"))
    api_income(
        db_session,
        stock,
        status=IncomeStatus.PAID,
        quantity=20,
        total_kopecks=60_000,
        per_unit_micro=30_000_000,
        pay_date=date(2026, 7, 15),
    )

    body = _expected_dividend(client, _item(stock.id, amount="99.00"))

    assert body["created"] == 0
    assert body["updated"] == 0
    assert body["skipped"] == 1
    assert "удалён" in body["warnings"][0]
    assert body["totals"]["expected_dividends"] == "0.00"
    db_session.rollback()
    rows = db_session.scalars(select(Income)).all()
    assert len(rows) == 1
    assert rows[0].status is IncomeStatus.PAID


def test_tradealmanac_sync_removes_the_forecast(client: TestClient, db_session: Session) -> None:
    class Source:
        def get_dividends(self, secid: str) -> list[DividendInfo]:
            return [
                DividendInfo(
                    secid=secid,
                    record_date=date(2026, 5, 18),
                    amount_per_unit_micro=30_000_000,
                    currency="RUB",
                    payment_date=date(2026, 6, 1),
                )
            ]

    stock = api_asset(db_session)
    api_buy(db_session, stock, quantity=20)
    _expected_dividend(client, _item(stock.id, amount="30.00"))

    stats = dividend_service.sync_dividends(db_session, Source(), stock)
    db_session.commit()

    assert stats.updated == 1
    rows = db_session.scalars(select(Income)).all()
    assert len(rows) == 1
    assert rows[0].status is IncomeStatus.PAID
    assert rows[0].source is DataSource.MOEX
    assert rows[0].quantity == 20
    totals = client.get("/api/income").json()["totals"]
    assert totals["expected_dividends"] == "0.00"
    assert totals["dividends_paid"] == "600.00"


def test_repeated_bulk_keeps_fields_that_were_not_sent(
    client: TestClient, db_session: Session
) -> None:
    stock = api_asset(db_session)
    api_buy(db_session, stock)
    _expected_dividend(
        client,
        _item(
            stock.id,
            amount="30.00",
            pay_date="2026-09-15",
            record_date="2026-05-01",
            note="Совет директоров",
        ),
    )

    body = _expected_dividend(client, _item(stock.id, amount="40.00"))

    item = body["items"][0]
    assert item["amount_per_unit"] == "40.000000"
    assert item["pay_date"] == "2026-09-15"
    assert item["record_date"] == "2026-05-01"
    assert item["note"] == "Совет директоров"
    assert body["updated"] == 1


def test_empty_items_are_rejected(client: TestClient) -> None:
    response = client.post("/api/income/expected-dividends", json={"year": YEAR, "items": []})

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "BAD_REQUEST"


def test_expected_dividend_with_zero_quantity(client: TestClient, db_session: Session) -> None:
    stock = api_asset(db_session)
    body = _expected_dividend(client, _item(stock.id, amount="30.00"))

    assert body["items"][0]["quantity"] == 0
    assert body["items"][0]["amount_total"] == "0.00"
    assert body["totals"]["expected_dividends"] == "0.00"
    assert client.get("/api/dashboard").json()["totals"]["expected_dividends"] == "0.00"


def test_overdue_expected_dividend_stays_in_totals(client: TestClient, db_session: Session) -> None:
    stock = api_asset(db_session)
    api_buy(db_session, stock, quantity=20)
    body = _expected_dividend(
        client,
        _item(
            stock.id,
            amount="30.00",
            pay_date="2026-01-15",
            record_date="2026-01-15",
        ),
    )

    assert body["items"][0]["is_overdue"] is True
    assert body["totals"]["expected_dividends"] == "600.00"

    listed = client.get("/api/income", params={"status": "EXPECTED", "kind": "DIVIDEND"}).json()
    assert listed["items"][0]["is_overdue"] is True
    assert listed["totals"]["expected_dividends"] == "600.00"
    assert client.get("/api/dashboard").json()["totals"]["expected_dividends"] == "600.00"


def test_openapi_contract_for_expected_dividends(client: TestClient) -> None:
    schema = client.get("/openapi.json").json()
    path = schema["paths"]["/api/income/expected-dividends"]["post"]

    assert path["summary"] == "Задать ожидаемые дивиденды за год"
    assert "201" in path["responses"]
    request_schema = path["requestBody"]["content"]["application/json"]["schema"]
    request_name = request_schema["$ref"].rsplit("/", 1)[-1]
    response_schema = path["responses"]["201"]["content"]["application/json"]["schema"]
    response_name = response_schema["$ref"].rsplit("/", 1)[-1]

    components = schema["components"]["schemas"]
    assert request_name == "ExpectedDividendsIn"
    assert set(components[request_name]["properties"]) == {"year", "items"}
    item_name = components[request_name]["properties"]["items"]["items"]["$ref"].rsplit("/", 1)[-1]
    assert set(components[item_name]["properties"]) == {
        "asset_id",
        "amount_per_unit",
        "pay_date",
        "record_date",
        "note",
    }
    assert response_name == "ExpectedDividendsResponse"
    assert set(components[response_name]["properties"]) == {
        "created",
        "updated",
        "skipped",
        "items",
        "totals",
        "warnings",
    }
    totals = components["IncomeTotalsOut"]["properties"]
    assert totals["expected_dividends"]["type"] == "string"
