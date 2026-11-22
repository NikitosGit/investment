"""Operation API schemas."""

from datetime import date
from decimal import Decimal
from typing import Any, Literal, Self

from pydantic import BaseModel, Field, model_validator

from app.core.enums import OperationSource, OperationType, PriceType
from app.core.errors import AppError, ErrorCode
from app.core.money import format_price
from app.db.models.operation import Operation
from app.schemas.common import ApiModel

type ManualOperationType = Literal[OperationType.BUY, OperationType.SELL]


def _reject_adjustment_type(data: Any) -> Any:
    """Raise a domain 400 for adjustments before Pydantic's enum check.

    The request schema advertises only ``BUY``/``SELL``; adjustments are
    import-only. Raising :class:`AppError` (rather than ``ValueError``) keeps
    the API contract at 400 instead of a generic 422.
    """

    if not isinstance(data, dict):
        return data
    raw_type = data.get("type")
    if raw_type is None:
        return data
    try:
        operation_type = OperationType(raw_type)
    except (TypeError, ValueError):
        return data
    if operation_type in (OperationType.BUY, OperationType.SELL):
        return data
    raise AppError(
        ErrorCode.BAD_REQUEST,
        "Корректировки создаются только импортом брокерского отчёта",
        status_code=400,
        details={"type": operation_type.value},
    )


class OperationCreateIn(BaseModel):
    """Request body for creating an operation."""

    asset_id: int
    type: ManualOperationType
    trade_date: date
    quantity: int = Field(gt=0)
    price: Decimal = Field(gt=0, decimal_places=6)
    price_type: PriceType
    note: str | None = Field(default=None, max_length=500)

    @model_validator(mode="before")
    @classmethod
    def _manual_type_only(cls, data: Any) -> Any:
        return _reject_adjustment_type(data)


class OperationUpdateIn(BaseModel):
    """Request body for a partial operation update."""

    type: ManualOperationType | None = None
    trade_date: date | None = None
    quantity: int | None = Field(default=None, gt=0)
    price: Decimal | None = Field(default=None, gt=0, decimal_places=6)
    price_type: PriceType | None = None
    note: str | None = Field(default=None, max_length=500)

    @model_validator(mode="before")
    @classmethod
    def _manual_type_only(cls, data: Any) -> Any:
        return _reject_adjustment_type(data)

    @model_validator(mode="after")
    def _require_changes(self) -> Self:
        if not self.model_fields_set:
            raise ValueError("Нужно передать хотя бы одно поле")
        for field in self.model_fields_set - {"note"}:
            if getattr(self, field) is None:
                raise ValueError(f"Поле {field} не может быть null")
        return self


class OperationResponse(ApiModel):
    """An operation as returned by the API."""

    id: int
    asset_id: int
    type: OperationType
    trade_date: date
    quantity: int
    input_price: str
    input_price_type: PriceType
    price_rub: str
    note: str | None
    source: OperationSource

    @classmethod
    def from_operation(cls, operation: Operation) -> Self:
        return cls(
            id=operation.id,
            asset_id=operation.asset_id,
            type=operation.type,
            trade_date=operation.trade_date,
            quantity=operation.quantity,
            input_price=format_price(operation.input_price_micro),
            input_price_type=operation.input_price_type,
            price_rub=format_price(operation.price_micro),
            note=operation.note,
            source=operation.source,
        )


class OperationListResponse(ApiModel):
    """A list of operations."""

    items: list[OperationResponse]
