"""Validation and monetary invariants of income write operations.

Monetary values are expressed in rubles as :class:`~decimal.Decimal` (an
``int`` is treated as whole rubles) and converted to integer kopecks or
millionths here, so the service functions stay focused on the workflow.
"""

from datetime import date
from decimal import Decimal

from app.core.enums import DataSource, IncomeKind
from app.core.errors import AppError, ErrorCode
from app.core.money import (
    quantity_cost_kopecks,
    rubles_to_kopecks,
    rubles_to_micro,
    unit_price_from_total_micro,
)
from app.db.models.income import Income
from app.services.income_overlap import expected_dividend_key_year

UPDATE_FIELDS = frozenset(
    {"amount_total", "amount_per_unit", "quantity", "record_date", "pay_date", "note"}
)
EXPECTED_UPDATE_FIELDS = frozenset({"amount_per_unit", "record_date", "note"})
MANUAL_EXPECTED_DIVIDEND_UPDATE_FIELDS = EXPECTED_UPDATE_FIELDS | {"pay_date"}

MoneyInput = Decimal | int


def is_manual_expected_dividend(income: Income) -> bool:
    """Return true for a manually entered expected dividend.

    Only such rows may change their pay date: a MOEX coupon uses its pay date
    as the schedule key, and the external id of a manual expected dividend
    already covers the year.
    """

    return income.kind is IncomeKind.DIVIDEND and income.source is DataSource.MANUAL


def positive_kopecks(value: MoneyInput, field: str) -> int:
    """Convert rubles to kopecks, rejecting non-positive amounts."""

    kopecks = rubles_to_kopecks(value)
    if kopecks <= 0:
        raise AppError(
            ErrorCode.BAD_REQUEST,
            "Сумма дохода должна быть больше нуля",
            status_code=400,
            details={field: str(value)},
        )
    return kopecks


def positive_micro(value: MoneyInput, field: str) -> int:
    """Convert rubles to millionths, rejecting non-positive amounts."""

    micro = rubles_to_micro(value)
    if micro <= 0:
        raise AppError(
            ErrorCode.BAD_REQUEST,
            "Сумма на единицу должна быть больше нуля",
            status_code=400,
            details={field: str(value)},
        )
    return micro


def ensure_quantity(quantity: int) -> None:
    """Reject negative quantities (zero is valid for paid incomes)."""

    if quantity < 0:
        raise AppError(
            ErrorCode.BAD_REQUEST,
            "Количество не может быть отрицательным",
            status_code=400,
            details={"quantity": quantity},
        )


def ensure_expected_pay_date_year(income: Income, pay_date: date) -> None:
    """Reject moving a manual expected dividend out of its key year.

    The year is part of the idempotency key. Changing it in place would allow a
    second forecast for the new year and a double count, so the year can only be
    changed by deleting the row and creating a new one.
    """

    key_year = expected_dividend_key_year(income)
    if key_year is not None and pay_date.year != key_year:
        raise AppError(
            ErrorCode.BAD_REQUEST,
            "Год даты выплаты не совпадает с годом прогноза; "
            "для смены года удалите прогноз и создайте новый",
            status_code=400,
            details={
                "income_id": income.id,
                "year": key_year,
                "pay_date": pay_date.isoformat(),
            },
        )


def ensure_expected_record_date_year(income: Income, record_date: date | None) -> None:
    """Reject a registry date outside the key year of a manual forecast.

    ``record_date`` drives the entitled quantity and participates in the
    PAID/EXPECTED overlap. A different year would let a later ``mark-paid``
    touch a forecast of another year, so only the key year (or ``None``) is
    accepted.
    """

    if record_date is None:
        return
    key_year = expected_dividend_key_year(income)
    if key_year is not None and record_date.year != key_year:
        raise AppError(
            ErrorCode.BAD_REQUEST,
            "Год даты реестра не совпадает с годом прогноза",
            status_code=400,
            details={
                "income_id": income.id,
                "year": key_year,
                "record_date": record_date.isoformat(),
            },
        )


def apply_expected_changes(income: Income, changes: dict) -> None:
    """Apply editable fields to an expected income.

    The quantity and total of every expected row are derived from the current
    position, so they are immutable. A MOEX coupon additionally owns a provider
    schedule: its pay date is the key of that schedule and of the
    ``external_id`` used for synchronization, and its per-unit amount would be
    overwritten on the next sync. A manually entered expected dividend may
    change its per-unit amount, pay date, record date and note.
    """

    manual_dividend = is_manual_expected_dividend(income)
    allowed = MANUAL_EXPECTED_DIVIDEND_UPDATE_FIELDS if manual_dividend else EXPECTED_UPDATE_FIELDS
    rejected = sorted(set(changes) - allowed)
    if rejected:
        message = (
            "Ожидаемый дивиденд рассчитывается от количества бумаг: "
            "количество и сумма не редактируются"
            if manual_dividend
            else "Ожидаемый купон рассчитывается автоматически, а его дата выплаты — "
            "ключ расписания MOEX и не может быть изменена"
        )
        raise AppError(
            ErrorCode.BAD_REQUEST,
            message,
            status_code=400,
            details={"income_id": income.id, "fields": rejected},
        )

    if "amount_per_unit" in changes:
        if not manual_dividend and income.source is DataSource.MOEX:
            raise AppError(
                ErrorCode.BAD_REQUEST,
                "Сумма ожидаемого купона MOEX задается расписанием и будет "
                "перезаписана при синхронизации",
                status_code=400,
                details={"income_id": income.id, "field": "amount_per_unit"},
            )
        income.amount_per_unit_micro = positive_micro(changes["amount_per_unit"], "amount_per_unit")
    if "pay_date" in changes:
        ensure_expected_pay_date_year(income, changes["pay_date"])
        income.pay_date = changes["pay_date"]
    if "record_date" in changes:
        ensure_expected_record_date_year(income, changes["record_date"])
        income.record_date = changes["record_date"]
    if "note" in changes:
        income.note = changes["note"]


def apply_paid_changes(income: Income, changes: dict) -> None:
    """Apply changes to a paid income, keeping the recorded total authoritative.

    * total provided -> the total wins and the per-unit value is derived from
      it (``None`` for a zero quantity);
    * only per-unit provided -> the total is derived from it (``0`` for a zero
      quantity);
    * only quantity provided -> the recorded total is preserved and the
      per-unit value is re-derived from it (``None`` for a zero quantity).
    """

    total_given = "amount_total" in changes
    per_unit_given = "amount_per_unit" in changes
    quantity_given = "quantity" in changes

    if quantity_given:
        ensure_quantity(changes["quantity"])
        income.quantity = changes["quantity"]
    if per_unit_given:
        income.amount_per_unit_micro = positive_micro(changes["amount_per_unit"], "amount_per_unit")
    if "record_date" in changes:
        income.record_date = changes["record_date"]
    if "pay_date" in changes:
        income.pay_date = changes["pay_date"]
    if "note" in changes:
        income.note = changes["note"]

    quantity = income.quantity or 0
    if total_given:
        total_kopecks = positive_kopecks(changes["amount_total"], "amount_total")
        income.amount_total_kopecks = total_kopecks
        income.amount_per_unit_micro = unit_price_from_total_micro(total_kopecks, quantity)
    elif per_unit_given:
        income.amount_total_kopecks = quantity_cost_kopecks(
            quantity, income.amount_per_unit_micro or 0
        )
    elif quantity_given:
        total_kopecks = income.amount_total_kopecks
        if quantity > 0 and total_kopecks is not None:
            income.amount_per_unit_micro = unit_price_from_total_micro(total_kopecks, quantity)
        elif quantity == 0:
            income.amount_per_unit_micro = None

    if income.quantity is None or income.amount_total_kopecks is None:
        raise AppError(
            ErrorCode.BAD_REQUEST,
            "У выплаченного дохода должны быть заполнены количество и сумма",
            status_code=400,
            details={"income_id": income.id},
        )
