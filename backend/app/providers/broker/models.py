"""Database- and API-independent data structures produced by the parser.

Prices use :class:`~decimal.Decimal` and never binary floats. Money is
quantized to two decimals and unit prices to six decimals, mirroring
:mod:`app.core.money`.
"""

from dataclasses import dataclass, field
from datetime import date, time
from decimal import Decimal
from enum import StrEnum
from typing import Any, Literal, TypedDict

from app.core.enums import OperationType, PriceType

__all__ = [
    "CommissionKind",
    "IssueCode",
    "IssueSeverity",
    "ParsedAssetInfo",
    "ParsedBalance",
    "ParsedCommission",
    "ParsedDeal",
    "ParsedIssue",
    "ParsedReport",
    "ReportCounts",
    "Section",
    "empty_counts",
]

type IssueSeverity = Literal["warning", "error"]


class IssueCode(StrEnum):
    """Stable row/section issue codes consumed by the preview API."""

    ROW_INVALID = "ROW_INVALID"
    UNEXECUTED_DEALS = "UNEXECUTED_DEALS"
    SETTLED_DEALS = "SETTLED_DEALS"
    SECTION_EMPTY = "SECTION_EMPTY"
    BROKER_UNKNOWN = "BROKER_UNKNOWN"
    SETTLEMENT_CURRENCY_UNSUPPORTED = "SETTLEMENT_CURRENCY_UNSUPPORTED"
    BALANCE_IDENTITY_MISSING = "BALANCE_IDENTITY_MISSING"
    COMMISSION_INVALID = "COMMISSION_INVALID"
    TRADE_TIME_INVALID = "TRADE_TIME_INVALID"


class Section(StrEnum):
    """Report sections referenced by issues and counters."""

    HEADER = "header"
    DEALS = "1.1"
    UNEXECUTED = "1.2"
    SETTLED = "1.3"
    CASH = "2."
    BALANCES = "3.1"
    ASSETS = "4.1"


class CommissionKind(StrEnum):
    """Broker, exchange and clearing fees recorded per deal."""

    BROKER = "BROKER"
    EXCHANGE = "EXCHANGE"
    CLEARING = "CLEARING"


class ReportCounts(TypedDict):
    """Typed counters returned with every parsed report."""

    deals_total: int
    deals_buy: int
    deals_sell: int
    unexecuted_1_2: int
    settled_1_3: int
    cash_operations_2: int


def empty_counts() -> ReportCounts:
    """Return counters with all values set to zero."""

    return ReportCounts(
        deals_total=0,
        deals_buy=0,
        deals_sell=0,
        unexecuted_1_2=0,
        settled_1_3=0,
        cash_operations_2=0,
    )


@dataclass(slots=True)
class ParsedCommission:
    """One fee charged for a deal.

    Fees are informational: the import service records them in ``note`` and
    never adds them to the deal amount.
    """

    kind: CommissionKind
    amount: Decimal
    currency: str | None


@dataclass(slots=True)
class ParsedDeal:
    """One executed deal from section 1.1."""

    row_number: int
    trade_number: str
    order_number: str | None
    trade_date: date
    trade_time: time | None
    venue: str | None
    side: OperationType
    asset_name: str
    code: str
    board: str | None
    price: Decimal
    price_currency: PriceType
    quantity: int
    amount_no_akd: Decimal
    akd: Decimal
    amount_total: Decimal
    settlement_type: str | None
    settlement_currency: str | None
    commissions: list[ParsedCommission]
    note: str | None


@dataclass(slots=True)
class ParsedBalance:
    """One security position from section 3.1."""

    row_number: int
    name: str
    code: str
    isin: str | None
    incoming: int
    credited: int
    debited: int
    outgoing: int
    planned_outgoing: int


@dataclass(slots=True)
class ParsedAssetInfo:
    """One security description from section 4.1."""

    row_number: int
    name: str
    code: str
    isin: str | None
    state_reg_code: str | None
    type_text: str | None
    issuer: str | None


@dataclass(slots=True)
class ParsedIssue:
    """A non-fatal row or section problem found while parsing."""

    severity: IssueSeverity
    code: IssueCode
    section: Section
    row_number: int
    message: str
    details: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class ParsedReport:
    """Everything the parser extracts from a broker report."""

    broker: str
    period_from: date
    period_to: date
    report_date: date | None
    deals: list[ParsedDeal] = field(default_factory=list)
    balances: list[ParsedBalance] = field(default_factory=list)
    assets: list[ParsedAssetInfo] = field(default_factory=list)
    issues: list[ParsedIssue] = field(default_factory=list)
    counts: ReportCounts = field(default_factory=empty_counts)
    broker_raw: str | None = None
