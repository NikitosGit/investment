"""Provider-independent dividend types.

Both the legacy MOEX ISS provider and the TradeAlmanac provider return these
records, so the synchronization service does not depend on a concrete source.
"""

from dataclasses import dataclass
from datetime import date
from typing import Protocol


@dataclass(frozen=True, slots=True)
class DividendInfo:
    """A dividend payment with its registry close date.

    ``payment_date`` is optional because not every source publishes it. The
    amount is the dividend per one share.
    """

    secid: str
    record_date: date
    amount_per_unit_micro: int
    currency: str = "RUB"
    payment_date: date | None = None


class DividendSource(Protocol):
    """Minimal interface required by the dividend synchronization service."""

    def get_dividends(self, secid: str) -> list[DividendInfo]:
        """Return the dividend history of a security."""
