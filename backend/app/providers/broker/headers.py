"""Canonical broker report columns and tolerant header matching.

Header texts are brittle: a report can rename ``Вид сделки`` to ``Тип сделки``
or add a trailing period to a section number. This module keeps one source of
truth for the column labels and resolves aliases after a light normalization
(casefold, whitespace collapse, ``ё`` → ``е``, trailing punctuation).
"""

from collections.abc import Iterable, Mapping

__all__ = [
    "ASSET_COLUMNS",
    "BALANCE_COLUMNS",
    "DEAL_COLUMNS",
    "KNOWN_LABELS",
    "find_column",
    "normalize_header",
    "resolve_headers",
]

# Semantic field -> canonical label. The import service should rely on the
# semantic fields of ``ParsedDeal``/``ParsedBalance`` rather than these texts.
DEAL_COLUMNS = {
    "trade_number": "Номер сделки",
    "order_number": "Номер поручения",
    "trade_date": "Дата заключения",
    "trade_time": "Время",
    "venue": "Торговая площадка",
    "side": "Вид сделки",
    "asset_name": "Наименование актива",
    "code": "Код актива",
    "price": "Цена за единицу",
    "price_currency": "Валюта цены",
    "quantity": "Количество",
    "amount_no_akd": "Сумма (без НКД)",
    "akd": "НКД",
    "amount_total": "Сумма сделки",
    "settlement_type": "Тип расчета по сделке",
    "settlement_currency": "Валюта расчетов",
    "board": "Режим торгов",
    "commission_broker": "Комиссия брокера",
    "commission_broker_currency": "Валюта комиссии",
    "commission_exchange": "Комиссия биржи",
    "commission_exchange_currency": "Валюта комиссии биржи",
    "commission_clearing": "Комиссия клир. центра",
    "commission_clearing_currency": "Валюта комиссии клир. центра",
}

BALANCE_COLUMNS = {
    "name": "Наименование актива",
    "code": "Код актива",
    "isin": "ISIN",
    "incoming": "Входящий остаток",
    "credited": "Зачисление",
    "debited": "Списание",
    "outgoing": "Исходящий остаток",
    "planned_outgoing": "Плановый исходящий остаток",
}

ASSET_COLUMNS = {
    "name": "Наименование актива",
    "code": "Код актива",
    "isin": "ISIN",
    "state_reg_code": "Код государственной регистрации",
    "type_text": "Тип",
    "issuer": "Наименование эмитента",
}

# Canonical label -> accepted spellings. The canonical spelling is always
# accepted implicitly; aliases cover the renames observed in broker reports.
HEADER_ALIASES: dict[str, tuple[str, ...]] = {
    "Наименование актива": ("Наименование бумаги", "Наименование инструмента"),
    "Код актива": ("Код бумаги", "Тикер"),
    "ISIN": ("ISIN код", "ISIN бумаги"),
    "Вид сделки": ("Тип сделки", "Направление сделки"),
    "Дата заключения": ("Дата сделки",),
    "Цена за единицу": ("Цена",),
    "Сумма (без НКД)": ("Сумма без НКД",),
    "Тип расчета по сделке": ("Тип расчета",),
    "Валюта расчетов": ("Валюта суммы",),
    "Тип": ("Тип актива",),
    "Наименование эмитента": ("Эмитент",),
    "Комиссия клир. центра": ("Комиссия клиринга", "Комиссия клирингового центра"),
    "Валюта комиссии клир. центра": (
        "Валюта комиссии клиринга",
        "Валюта комиссии клирингового центра",
    ),
}

KNOWN_LABELS = frozenset(
    list(DEAL_COLUMNS.values()) + list(BALANCE_COLUMNS.values()) + list(ASSET_COLUMNS.values())
)


def normalize_header(value: object) -> str:
    """Normalize a header for comparison without changing its meaning."""

    if value is None:
        return ""
    text = " ".join(str(value).split()).casefold().replace("ё", "е")
    return text.rstrip(" .:")


def _aliases(label: str) -> tuple[str, ...]:
    return (label, *HEADER_ALIASES.get(label, ()))


def find_column(headers: Mapping[str, int], label: str) -> int | None:
    """Return the column index for ``label`` or its known alias."""

    normalized = {normalize_header(key): column for key, column in headers.items()}
    for alias in _aliases(label):
        column = normalized.get(normalize_header(alias))
        if column is not None:
            return column
    return None


def resolve_headers(
    headers: Mapping[str, int], labels: Iterable[str] = KNOWN_LABELS
) -> dict[str, int]:
    """Map canonical labels to columns, resolving aliases and normalizing text."""

    normalized = {normalize_header(key): column for key, column in headers.items()}
    resolved: dict[str, int] = {}
    for label in labels:
        for alias in _aliases(label):
            column = normalized.get(normalize_header(alias))
            if column is not None:
                resolved[label] = column
                break
    return resolved
