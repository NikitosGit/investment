"""Domain enumerations shared by the database, provider and API layers.

All enums inherit :class:`enum.StrEnum`, so their values are plain strings and
are stored verbatim in the database.
"""

from enum import StrEnum


class AssetType(StrEnum):
    """Supported security types."""

    STOCK = "STOCK"
    BOND = "BOND"


class OperationType(StrEnum):
    """Portfolio operations.

    ``ADJUST_IN``/``ADJUST_OUT`` are reconciliation operations created by the
    broker import for corporate actions. They change quantity only and never
    touch the cost basis.
    """

    BUY = "BUY"
    SELL = "SELL"
    ADJUST_IN = "ADJUST_IN"
    ADJUST_OUT = "ADJUST_OUT"


class PriceType(StrEnum):
    """How a price is expressed."""

    RUB = "RUB"
    PERCENT = "PERCENT"


class IncomeKind(StrEnum):
    """Income kinds."""

    DIVIDEND = "DIVIDEND"
    COUPON = "COUPON"


class IncomeStatus(StrEnum):
    """Income lifecycle states."""

    EXPECTED = "EXPECTED"
    PAID = "PAID"


class IncomeByYearMode(StrEnum):
    """Income scope of the dashboard by-year chart."""

    ALL = "all"
    PAID = "paid"
    EXPECTED = "expected"


class DataSource(StrEnum):
    """Where a record came from."""

    MOEX = "MOEX"
    MANUAL = "MANUAL"


class OperationSource(StrEnum):
    """How an operation entered the portfolio."""

    MANUAL = "MANUAL"
    BROKER = "BROKER"
