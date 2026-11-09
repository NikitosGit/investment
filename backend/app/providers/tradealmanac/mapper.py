"""Mapping of TradeAlmanac public API payloads to provider schemas."""

from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any

from app.core.money import rubles_to_micro
from app.providers.dividends import DividendInfo
from app.providers.tradealmanac.errors import TradeAlmanacUnavailable


def _text(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _parse_date(value: Any) -> date | None:
    text = _text(value)
    if text is None:
        return None
    try:
        return date.fromisoformat(text[:10])
    except ValueError:
        return None


def _positive_decimal(value: Any) -> Decimal | None:
    text = _text(value)
    if text is None:
        return None
    try:
        amount = Decimal(text.replace(",", "."))
    except (ArithmeticError, InvalidOperation, ValueError):
        return None
    return amount if amount > 0 else None


def parse_dividends(payload: dict[str, Any], *, ticker: str) -> list[DividendInfo]:
    """Parse paid dividend events of one security.

    TradeAlmanac returns a detailed event list; only rows marked ``paid`` are
    relevant for the income history. The registry close date is authoritative
    for the position quantity. Duplicate registry dates keep the last event.
    """

    data = payload.get("data")
    if not isinstance(data, dict):
        raise TradeAlmanacUnavailable(
            "TradeAlmanac вернул неожиданный формат данных",
            details={"ticker": ticker},
        )

    events = data.get("events")
    if events is None:
        events = []
    if not isinstance(events, list):
        raise TradeAlmanacUnavailable(
            "TradeAlmanac вернул неожиданный список событий",
            details={"ticker": ticker},
        )

    by_date: dict[date, DividendInfo] = {}
    for event in events:
        if not isinstance(event, dict):
            continue
        if (_text(event.get("status")) or "").lower() != "paid":
            continue

        record_date = _parse_date(event.get("record_date"))
        amount = _positive_decimal(event.get("amount"))
        if record_date is None or amount is None:
            continue

        currency = (_text(event.get("currency")) or "RUB").upper()
        if currency == "SUR":
            currency = "RUB"

        by_date[record_date] = DividendInfo(
            secid=_text(event.get("ticker")) or ticker,
            record_date=record_date,
            amount_per_unit_micro=rubles_to_micro(amount),
            currency=currency,
            payment_date=_parse_date(event.get("payment_date")),
        )

    return [by_date[key] for key in sorted(by_date)]
