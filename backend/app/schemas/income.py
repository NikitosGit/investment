"""Income API schemas.

Totals cross the API boundary as fixed two-decimal strings, while a per-unit
amount keeps six decimals so a bulk forecast can be reopened without losing
precision. Expected coupons return computed quantity and amount; paid rows
return the stored values.
"""

from datetime import date
from decimal import Decimal
from typing import Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.core.enums import DataSource, IncomeKind, IncomeStatus
from app.core.money import format_money, format_price
from app.schemas.common import ApiModel
from app.services.dividend_service import DividendSyncResult
from app.services.income_service import IncomeTotals, IncomeView


class IncomeItem(ApiModel):
    """A dividend or coupon as returned by the API."""

    id: int
    asset_id: int
    asset_secid: str
    kind: IncomeKind
    status: IncomeStatus
    amount_per_unit: str | None
    quantity: int | None
    amount_total: str | None
    currency: str
    record_date: date | None
    pay_date: date
    source: DataSource
    note: str | None
    is_overdue: bool

    @classmethod
    def from_view(cls, view: IncomeView) -> Self:
        income = view.income
        per_unit = (
            format_price(income.amount_per_unit_micro)
            if income.amount_per_unit_micro is not None
            else None
        )
        total = (
            format_money(view.amount_total_kopecks)
            if view.amount_total_kopecks is not None
            else None
        )
        return cls(
            id=income.id,
            asset_id=income.asset_id,
            asset_secid=view.asset_secid,
            kind=income.kind,
            status=income.status,
            amount_per_unit=per_unit,
            quantity=view.quantity,
            amount_total=total,
            currency=income.currency,
            record_date=income.record_date,
            pay_date=income.pay_date,
            source=income.source,
            note=income.note,
            is_overdue=view.is_overdue,
        )


class IncomeTotalsOut(ApiModel):
    """Portfolio income totals."""

    dividends_paid: str
    coupons_paid: str
    expected_coupons: str
    expected_dividends: str

    @classmethod
    def from_totals(cls, totals: IncomeTotals) -> Self:
        return cls(
            dividends_paid=format_money(totals.dividends_paid_kopecks),
            coupons_paid=format_money(totals.coupons_paid_kopecks),
            expected_coupons=format_money(totals.expected_coupons_kopecks),
            expected_dividends=format_money(totals.dividends_expected_kopecks),
        )


class IncomeListResponse(ApiModel):
    """A list of incomes with portfolio totals."""

    items: list[IncomeItem]
    totals: IncomeTotalsOut


class DividendSyncErrorOut(ApiModel):
    """One asset that failed during a dividend synchronization."""

    asset_id: int
    secid: str
    error: str


class DividendSyncResponse(ApiModel):
    """Summary of a dividend synchronization.

    ``updated`` counts created and recalculated dividends. The amount is the
    sum of the quantities on their registry close dates multiplied by the
    dividend per share.
    """

    assets: int
    updated: int
    failed: int
    amount_total: str
    errors: list[DividendSyncErrorOut]

    @classmethod
    def from_result(cls, result: DividendSyncResult) -> Self:
        return cls(
            assets=result.assets,
            updated=result.updated,
            failed=result.failed,
            amount_total=format_money(result.total_kopecks),
            errors=[
                DividendSyncErrorOut(
                    asset_id=item.asset_id,
                    secid=item.secid,
                    error=item.error,
                )
                for item in result.errors
            ],
        )


class IncomeCreateIn(BaseModel):
    """Request body for adding an actual dividend or coupon."""

    model_config = ConfigDict(extra="forbid")

    asset_id: int
    kind: IncomeKind
    amount_total: Decimal = Field(gt=0, decimal_places=2)
    pay_date: date
    quantity: int | None = Field(default=None, ge=0)
    amount_per_unit: Decimal | None = Field(default=None, gt=0, decimal_places=6)
    record_date: date | None = None
    note: str | None = Field(default=None, max_length=500)


class IncomeUpdateIn(BaseModel):
    """Request body for a partial income update."""

    model_config = ConfigDict(extra="forbid")

    amount_total: Decimal | None = Field(default=None, gt=0, decimal_places=2)
    amount_per_unit: Decimal | None = Field(default=None, gt=0, decimal_places=6)
    quantity: int | None = Field(default=None, ge=0)
    record_date: date | None = None
    pay_date: date | None = None
    note: str | None = Field(default=None, max_length=500)

    @model_validator(mode="after")
    def _require_changes(self) -> Self:
        if not self.model_fields_set:
            raise ValueError("Нужно передать хотя бы одно поле")
        for field in self.model_fields_set - {"note", "record_date"}:
            if getattr(self, field) is None:
                raise ValueError(f"Поле {field} не может быть null")
        return self


class MarkPaidIn(BaseModel):
    """Request body for confirming an expected coupon."""

    model_config = ConfigDict(extra="forbid")

    amount_total: Decimal | None = Field(default=None, gt=0, decimal_places=2)
    pay_date: date | None = None


class ExpectedDividendItemIn(BaseModel):
    """One expected dividend of a bulk request, in rubles per unit."""

    model_config = ConfigDict(extra="forbid")

    asset_id: int
    amount_per_unit: Decimal = Field(gt=0, decimal_places=6)
    pay_date: date | None = None
    record_date: date | None = None
    note: str | None = Field(default=None, max_length=500)


class ExpectedDividendsIn(BaseModel):
    """Request body for a bulk upsert of expected dividends of one year."""

    model_config = ConfigDict(extra="forbid")

    year: int
    items: list[ExpectedDividendItemIn]


class ExpectedDividendsResponse(ApiModel):
    """Counters, touched rows, portfolio totals and skip warnings."""

    created: int
    updated: int
    skipped: int
    items: list[IncomeItem]
    totals: IncomeTotalsOut
    warnings: list[str]
