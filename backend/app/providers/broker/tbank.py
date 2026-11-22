"""Parser for the T-Bank broker report format.

Only the sections needed by the import are parsed: executed deals (1.1),
security balances (3.1) and security descriptions (4.1). Sections 1.2, 1.3
and 2 are counted but deliberately ignored, because skipping unsupported
instruments and cash operations is the import service's responsibility.
"""

import re
from collections.abc import Sequence
from datetime import date, datetime, time
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

from app.core.enums import OperationType, PriceType
from app.providers.broker.errors import BrokerReportError, BrokerReportErrorCode
from app.providers.broker.grid import XlsxGrid, XlsxSource
from app.providers.broker.headers import (
    ASSET_COLUMNS,
    BALANCE_COLUMNS,
    DEAL_COLUMNS,
    resolve_headers,
)
from app.providers.broker.models import (
    CommissionKind,
    IssueCode,
    ParsedAssetInfo,
    ParsedBalance,
    ParsedCommission,
    ParsedDeal,
    ParsedIssue,
    ParsedReport,
    ReportCounts,
    Section,
)

__all__ = ["parse_tbank_report"]

SHEET_NAME = "broker_rep"
# The report prints the legal entity (``АО «ТБанк»``); the adapter exposes the
# brand name expected by the import summary and the frontend.
BROKER_NAME = "Т-Банк"

_MONEY_QUANTUM = Decimal("0.01")
_PRICE_QUANTUM = Decimal("0.000001")
_NOTE_LIMIT = 500
_PERIOD_PATTERN = re.compile(r"(\d{2}\.\d{2}\.\d{4})\s*[-–—]\s*(\d{2}\.\d{2}\.\d{4})")
_DATE_PATTERN = re.compile(r"\b(\d{2}\.\d{2}\.\d{4})\b")
_INTEGER_PATTERN = re.compile(r"[+-]?\d+")

_SECTION_PREFIXES = ("1.1", "1.2", "1.3", "2.", "3.1", "3.2", "4.1", "4.2")

_DEAL_REQUIRED_HEADERS = (
    DEAL_COLUMNS["trade_number"],
    DEAL_COLUMNS["trade_date"],
    DEAL_COLUMNS["side"],
    DEAL_COLUMNS["asset_name"],
    DEAL_COLUMNS["code"],
    DEAL_COLUMNS["price"],
    DEAL_COLUMNS["price_currency"],
    DEAL_COLUMNS["quantity"],
    DEAL_COLUMNS["amount_total"],
    DEAL_COLUMNS["settlement_currency"],
)
_BALANCE_REQUIRED_HEADERS = (
    BALANCE_COLUMNS["name"],
    BALANCE_COLUMNS["code"],
    BALANCE_COLUMNS["isin"],
    BALANCE_COLUMNS["incoming"],
    BALANCE_COLUMNS["outgoing"],
)
_ASSET_REQUIRED_HEADERS = (
    ASSET_COLUMNS["name"],
    ASSET_COLUMNS["code"],
    ASSET_COLUMNS["isin"],
    ASSET_COLUMNS["type_text"],
)
_SIDES = {"покупка": OperationType.BUY, "продажа": OperationType.SELL}
_CURRENCIES = {"rub": PriceType.RUB, "%": PriceType.PERCENT}
_OPTIONAL_MOVEMENTS = frozenset(("credited", "debited", "planned_outgoing"))
# Old reports were issued by Tinkoff before the T-Bank rebrand. Markers must
# be whole tokens so a different legal name cannot be misclassified.
_TBANK_BROKER_PATTERN = re.compile(
    r"(?<![a-zа-я0-9])(?:тбанк|т-банк|тинькофф|tinkoff|tcs)(?![a-zа-я0-9])"
)

_COMMISSION_SPECS = (
    (
        CommissionKind.BROKER,
        "commission_broker",
        DEAL_COLUMNS["commission_broker"],
        DEAL_COLUMNS["commission_broker_currency"],
    ),
    (
        CommissionKind.EXCHANGE,
        "commission_exchange",
        DEAL_COLUMNS["commission_exchange"],
        DEAL_COLUMNS["commission_exchange_currency"],
    ),
    (
        CommissionKind.CLEARING,
        "commission_clearing",
        DEAL_COLUMNS["commission_clearing"],
        DEAL_COLUMNS["commission_clearing_currency"],
    ),
)
_COMMISSION_LABELS = {
    CommissionKind.BROKER: "комиссия брокера",
    CommissionKind.EXCHANGE: "комиссия биржи",
    CommissionKind.CLEARING: "комиссия клиринга",
}


def parse_tbank_report(source: XlsxSource) -> ParsedReport:
    """Parse a T-Bank XLSX report without touching the network or database."""

    grid = XlsxGrid.load(source, sheet_name=SHEET_NAME)
    return _TbankParser(grid).parse()


class _TbankParser:
    """Stateful parser for a single T-Bank report."""

    def __init__(self, grid: XlsxGrid) -> None:
        self._grid = grid
        self._sections: dict[str, int] = {}
        self._issues: list[ParsedIssue] = []

    def parse(self) -> ParsedReport:
        """Extract the supported sections and return the import contract."""

        for prefix in _SECTION_PREFIXES:
            row = self._grid.section_row(prefix)
            if row is not None:
                self._sections[prefix] = row

        self._require_section("1.1")
        self._require_section("3.1")
        self._require_section("4.1")
        period_from, period_to = self._parse_period()

        deals = self._parse_deals()
        balances = self._parse_balances()
        assets = self._parse_assets()

        unexecuted = self._count_rows("1.2", DEAL_COLUMNS["trade_number"])
        settled = self._count_rows("1.3", DEAL_COLUMNS["trade_number"])
        cash_operations = self._count_rows("2.", "Операция")

        if unexecuted:
            self._issues.append(
                ParsedIssue(
                    severity="warning",
                    code=IssueCode.UNEXECUTED_DEALS,
                    section=Section.UNEXECUTED,
                    row_number=self._sections["1.2"],
                    message=(f"Раздел 1.2 не импортируется: неисполненных сделок — {unexecuted}"),
                    details={"count": unexecuted},
                )
            )
        if settled:
            self._issues.append(
                ParsedIssue(
                    severity="warning",
                    code=IssueCode.SETTLED_DEALS,
                    section=Section.SETTLED,
                    row_number=self._sections["1.3"],
                    message=f"Раздел 1.3 не импортируется: сделок — {settled}",
                    details={"count": settled},
                )
            )

        counts = ReportCounts(
            deals_total=len(deals),
            deals_buy=sum(1 for deal in deals if deal.side == OperationType.BUY),
            deals_sell=sum(1 for deal in deals if deal.side == OperationType.SELL),
            unexecuted_1_2=unexecuted,
            settled_1_3=settled,
            cash_operations_2=cash_operations,
        )
        broker, broker_raw = self._parse_broker()
        return ParsedReport(
            broker=broker,
            broker_raw=broker_raw,
            period_from=period_from,
            period_to=period_to,
            report_date=self._parse_report_date(),
            deals=deals,
            balances=balances,
            assets=assets,
            issues=self._issues,
            counts=counts,
        )

    # ------------------------------------------------------------------
    # Section and header navigation
    # ------------------------------------------------------------------

    def _require_section(self, prefix: str) -> int:
        row = self._sections.get(prefix)
        if row is None:
            raise BrokerReportError(
                BrokerReportErrorCode.SECTION_NOT_FOUND,
                f"В отчёте не найден раздел {prefix}",
                details={"section": prefix},
            )
        return row

    def _section_end(self, section: str) -> int:
        start = self._sections[section]
        following = [row for row in self._sections.values() if row > start]
        return min(following) if following else self._grid.max_row + 1

    def _find_header(self, section: str, required: Sequence[str]) -> tuple[int, dict[str, int]]:
        """Locate the section header row and require all listed columns."""

        start = self._sections[section]
        end = self._section_end(section)
        for row in range(start + 1, end):
            headers = resolve_headers(self._grid.header_map(row))
            if all(label in headers for label in required):
                return row, headers
        raise BrokerReportError(
            BrokerReportErrorCode.HEADER_NOT_FOUND,
            f"В разделе {section} не найдены обязательные колонки",
            details={"section": section, "columns": list(required)},
        )

    def _is_repeated_header(self, row: int, labels: Sequence[str]) -> bool:
        headers = resolve_headers(self._grid.header_map(row), labels)
        return all(label in headers for label in labels)

    def _is_empty_deal_row(self, row: int, headers: dict[str, int]) -> bool:
        """A row without any deal key cell is an empty separator, not a deal."""

        keys = (
            "trade_number",
            "trade_date",
            "side",
            "code",
            "quantity",
            "price",
            "amount_total",
        )
        return all(not self._deal_text(row, headers, key) for key in keys)

    def _is_empty_balance_row(self, row: int, headers: dict[str, int]) -> bool:
        """A row without identity or movement cells is an empty separator."""

        labels = (
            BALANCE_COLUMNS["name"],
            BALANCE_COLUMNS["code"],
            BALANCE_COLUMNS["isin"],
            BALANCE_COLUMNS["incoming"],
            BALANCE_COLUMNS["credited"],
            BALANCE_COLUMNS["debited"],
            BALANCE_COLUMNS["outgoing"],
            BALANCE_COLUMNS["planned_outgoing"],
        )
        return all(not self._labeled_text(row, headers, label) for label in labels)

    def _is_empty_asset_row(self, row: int, headers: dict[str, int]) -> bool:
        """A row without any security description cell is an empty separator."""

        labels = (
            ASSET_COLUMNS["name"],
            ASSET_COLUMNS["code"],
            ASSET_COLUMNS["isin"],
            ASSET_COLUMNS["state_reg_code"],
            ASSET_COLUMNS["type_text"],
            ASSET_COLUMNS["issuer"],
        )
        return all(not self._labeled_text(row, headers, label) for label in labels)

    def _skip_row(self, row: int, labels: Sequence[str], *, empty: bool = False) -> bool:
        """Return ``True`` for empty rows, page footers and repeated headers."""

        return self._grid.is_footer_row(row) or empty or self._is_repeated_header(row, labels)

    def _count_rows(self, section: str, key_label: str) -> int:
        """Count data rows of an ignored section by a non-empty key column.

        A missing table header in an ignored section is not a fatal format
        error: the section is only counted for the preview summary.
        """

        if section not in self._sections:
            return 0
        header_row: int | None = None
        column: int | None = None
        end = self._section_end(section)
        for row in range(self._sections[section] + 1, end):
            headers = resolve_headers(self._grid.header_map(row), (key_label,))
            if key_label in headers:
                header_row = row
                column = headers[key_label]
                break
        if header_row is None or column is None:
            self._issues.append(
                ParsedIssue(
                    severity="warning",
                    code=IssueCode.SECTION_EMPTY,
                    section=Section(section),
                    row_number=self._sections[section],
                    message=f"В разделе {section} нет таблицы — раздел пропущен",
                    details={"count": 0},
                )
            )
            return 0
        count = 0
        for row in range(header_row + 1, end):
            if self._grid.is_footer_row(row):
                continue
            if self._is_repeated_header(row, (key_label,)):
                continue
            if self._grid.text(row, column):
                count += 1
        return count

    # ------------------------------------------------------------------
    # Report header
    # ------------------------------------------------------------------

    def _find_line(self, prefix: str) -> int | None:
        def matches(_row: int, values: tuple[object, ...]) -> bool:
            return any(
                isinstance(value, str) and " ".join(value.split()).startswith(prefix)
                for value in values
            )

        return self._grid.find_row(matches)

    def _parse_period(self) -> tuple[date, date]:
        row = self._grid.find_row(
            lambda _row, values: any(
                isinstance(value, str) and "за период" in " ".join(value.split()).lower()
                for value in values
            )
        )
        if row is None:
            raise BrokerReportError(
                BrokerReportErrorCode.PERIOD_NOT_FOUND,
                "В отчёте не найдена строка с периодом",
            )
        match = _PERIOD_PATTERN.search(self._grid.row_text(row))
        if match is None:
            raise BrokerReportError(
                BrokerReportErrorCode.PERIOD_NOT_FOUND,
                "Не удалось разобрать период отчёта",
                details={"row_number": row, "text": self._grid.row_text(row)},
            )
        period_from = _parse_date(match.group(1))
        period_to = _parse_date(match.group(2))
        if period_from is None or period_to is None:
            raise BrokerReportError(
                BrokerReportErrorCode.PERIOD_NOT_FOUND,
                "Не удалось разобрать период отчёта",
                details={"row_number": row, "text": self._grid.row_text(row)},
            )
        return period_from, period_to

    def _parse_broker(self) -> tuple[str, str | None]:
        """Return the canonical broker name and the original report value."""

        row = self._find_line("Брокер:")
        if row is None:
            # The adapter is format-specific; without the line we keep the
            # known T-Bank identity of this parser.
            return BROKER_NAME, None
        line = self._grid.row_text(row)
        original = line.split(":", 1)[1].strip() if ":" in line else line.strip()
        if _is_tbank_broker(original):
            return BROKER_NAME, original
        self._issues.append(
            ParsedIssue(
                severity="warning",
                code=IssueCode.BROKER_UNKNOWN,
                section=Section.HEADER,
                row_number=row,
                message=f"Неизвестный брокер: {original or line}",
                details={"broker": original or line},
            )
        )
        return original or line, original or line

    def _parse_report_date(self) -> date | None:
        row = self._find_line("Дата расчета:")
        if row is None:
            return None
        match = _DATE_PATTERN.search(self._grid.row_text(row))
        if match is None:
            return None
        return _parse_date(match.group(1))

    # ------------------------------------------------------------------
    # Section 1.1 — executed deals
    # ------------------------------------------------------------------

    def _parse_deals(self) -> list[ParsedDeal]:
        header_row, headers = self._find_header("1.1", _DEAL_REQUIRED_HEADERS)
        deals: list[ParsedDeal] = []
        end = self._section_end("1.1")
        for row in range(header_row + 1, end):
            if self._skip_row(
                row,
                _DEAL_REQUIRED_HEADERS,
                empty=self._is_empty_deal_row(row, headers),
            ):
                continue
            deal = self._parse_deal_row(row, headers)
            if deal is not None:
                deals.append(deal)
        return deals

    def _parse_deal_row(self, row: int, headers: dict[str, int]) -> ParsedDeal | None:
        trade_number = _identifier(self._deal_value(row, headers, "trade_number"))
        if trade_number is None:
            self._fail_row(row, Section.DEALS, "trade_number", "Не указан номер сделки")
            return None

        side_text = self._deal_text(row, headers, "side")
        side = _SIDES.get(side_text.casefold())
        if side is None:
            self._fail_row(
                row,
                Section.DEALS,
                "side",
                f"Неизвестный вид сделки: {side_text or 'пусто'}",
                side_text,
            )
            return None

        trade_date = _parse_date(self._deal_value(row, headers, "trade_date"))
        if trade_date is None:
            self._fail_row(
                row,
                Section.DEALS,
                "trade_date",
                "Не удалось разобрать дату заключения",
                self._deal_value(row, headers, "trade_date"),
            )
            return None

        time_value = self._deal_value(row, headers, "trade_time")
        trade_time = _parse_time(time_value)
        if not _is_blank(time_value) and trade_time is None:
            self._issues.append(
                ParsedIssue(
                    severity="warning",
                    code=IssueCode.TRADE_TIME_INVALID,
                    section=Section.DEALS,
                    row_number=row,
                    message="Не удалось разобрать время сделки",
                    details={"value": _json_value(time_value)},
                )
            )

        currency_text = self._deal_text(row, headers, "price_currency")
        price_currency = _CURRENCIES.get(currency_text.casefold())
        if price_currency is None:
            self._fail_row(
                row,
                Section.DEALS,
                "price_currency",
                f"Неподдерживаемая валюта цены: {currency_text or 'пусто'}",
                currency_text,
            )
            return None

        price = _parse_decimal(self._deal_value(row, headers, "price"), _PRICE_QUANTUM)
        if price is None or price <= 0:
            self._fail_row(
                row,
                Section.DEALS,
                "price",
                "Цена должна быть положительным числом",
                self._deal_value(row, headers, "price"),
            )
            return None

        quantity = _parse_int(self._deal_value(row, headers, "quantity"))
        if quantity is None or quantity <= 0:
            self._fail_row(
                row,
                Section.DEALS,
                "quantity",
                "Количество должно быть целым положительным числом",
                self._deal_value(row, headers, "quantity"),
            )
            return None

        amount_no_akd = self._money(row, headers, "amount_no_akd", Section.DEALS, required=True)
        amount_total = self._money(row, headers, "amount_total", Section.DEALS, required=True)
        akd = self._money(row, headers, "akd", Section.DEALS, required=False)
        if amount_no_akd is None or amount_total is None or akd is None:
            return None

        asset_name = self._deal_text(row, headers, "asset_name")
        code = self._deal_text(row, headers, "code")
        if not asset_name or not code:
            self._fail_row(
                row,
                Section.DEALS,
                "code" if not code else "asset_name",
                "Не указано наименование или код актива",
                code or asset_name,
            )
            return None

        settlement_currency = self._deal_text(row, headers, "settlement_currency") or None
        if settlement_currency is not None and settlement_currency.casefold() != "rub":
            self._issues.append(
                ParsedIssue(
                    severity="warning",
                    code=IssueCode.SETTLEMENT_CURRENCY_UNSUPPORTED,
                    section=Section.DEALS,
                    row_number=row,
                    message=(
                        "Сделка с расчётом не в RUB: "
                        f"{settlement_currency}; требуется проверка на этапе импорта"
                    ),
                    details={"value": settlement_currency},
                )
            )

        commissions = self._parse_commissions(row, headers)

        order_number = None
        if DEAL_COLUMNS["order_number"] in headers:
            order_number = _identifier(self._grid.value(row, headers[DEAL_COLUMNS["order_number"]]))

        note = self._build_note(trade_number, commissions)
        return ParsedDeal(
            row_number=row,
            trade_number=trade_number,
            order_number=order_number,
            trade_date=trade_date,
            trade_time=trade_time,
            venue=self._deal_text(row, headers, "venue") or None,
            side=side,
            asset_name=asset_name,
            code=code,
            board=self._deal_text(row, headers, "board") or None,
            price=price,
            price_currency=price_currency,
            quantity=quantity,
            amount_no_akd=amount_no_akd,
            akd=akd,
            amount_total=amount_total,
            settlement_type=self._deal_text(row, headers, "settlement_type") or None,
            settlement_currency=settlement_currency,
            commissions=commissions,
            note=note,
        )

    def _deal_value(self, row: int, headers: dict[str, int], key: str) -> object:
        column = headers.get(DEAL_COLUMNS[key])
        if column is None:
            return None
        return self._grid.value(row, column)

    def _deal_text(self, row: int, headers: dict[str, int], key: str) -> str:
        column = headers.get(DEAL_COLUMNS[key])
        if column is None:
            return ""
        return self._grid.text(row, column)

    def _money(
        self,
        row: int,
        headers: dict[str, int],
        key: str,
        section: Section,
        *,
        required: bool,
    ) -> Decimal | None:
        label = DEAL_COLUMNS[key]
        value = self._deal_value(row, headers, key)
        if _is_blank(value):
            if required:
                self._fail_row(row, section, key, f"Не указана сумма «{label}»", value)
                return None
            return Decimal("0.00")
        parsed = _parse_decimal(value, _MONEY_QUANTUM)
        if parsed is None:
            self._fail_row(row, section, key, f"Не удалось разобрать сумму «{label}»", value)
        return parsed

    def _parse_commissions(self, row: int, headers: dict[str, int]) -> list[ParsedCommission]:
        """Read informational fees; never include them in the deal amount."""

        commissions: list[ParsedCommission] = []
        for kind, field, amount_label, currency_label in _COMMISSION_SPECS:
            column = headers.get(amount_label)
            if column is None:
                continue
            value = self._grid.value(row, column)
            if _is_blank(value):
                continue
            amount = _parse_decimal(value, _MONEY_QUANTUM)
            if amount is None:
                # Fees are informational: a broken fee must not hide the deal.
                self._issues.append(
                    ParsedIssue(
                        severity="warning",
                        code=IssueCode.COMMISSION_INVALID,
                        section=Section.DEALS,
                        row_number=row,
                        message=f"Не удалось разобрать комиссию «{amount_label}»",
                        details={"field": field, "value": _json_value(value)},
                    )
                )
                continue
            commissions.append(
                ParsedCommission(
                    kind=kind,
                    amount=amount,
                    currency=self._labeled_text(row, headers, currency_label) or None,
                )
            )
        return commissions

    def _build_note(
        self,
        trade_number: str,
        commissions: list[ParsedCommission],
    ) -> str | None:
        fees = [
            _format_commission(commission) for commission in commissions if commission.amount > 0
        ]
        if not fees:
            return None
        return _truncate_note(f"Сделка №{trade_number}; " + "; ".join(fees))

    # ------------------------------------------------------------------
    # Section 3.1 — security balances
    # ------------------------------------------------------------------

    def _parse_balances(self) -> list[ParsedBalance]:
        header_row, headers = self._find_header("3.1", _BALANCE_REQUIRED_HEADERS)
        balances: list[ParsedBalance] = []
        end = self._section_end("3.1")
        for row in range(header_row + 1, end):
            if self._skip_row(
                row,
                _BALANCE_REQUIRED_HEADERS,
                empty=self._is_empty_balance_row(row, headers),
            ):
                continue
            name = self._labeled_text(row, headers, BALANCE_COLUMNS["name"])
            code = self._labeled_text(row, headers, BALANCE_COLUMNS["code"])
            isin = self._labeled_text(row, headers, BALANCE_COLUMNS["isin"])
            if not name:
                self._fail_row(
                    row,
                    Section.BALANCES,
                    "name",
                    "В строке остатков не указано наименование актива",
                )
                continue
            missing_identity = [
                field for field, value in (("code", code), ("isin", isin)) if not value
            ]
            if len(missing_identity) == 2:
                self._balance_identity_issue(row, missing_identity)
                continue
            if missing_identity:
                # Keep the position for the preview; the import service will
                # block it because ISIN-based chain checks cannot resolve it.
                self._balance_identity_issue(row, missing_identity)
            quantities: dict[str, int] = {}
            for key in (
                "incoming",
                "credited",
                "debited",
                "outgoing",
                "planned_outgoing",
            ):
                column = headers.get(BALANCE_COLUMNS[key])
                value = self._grid.value(row, column) if column is not None else None
                if key in _OPTIONAL_MOVEMENTS and (column is None or _is_blank(value)):
                    # A blank movement cell means no movement, not a lost row.
                    quantities[key] = 0
                    continue
                parsed = _parse_int(value)
                if parsed is None:
                    self._fail_row(
                        row,
                        Section.BALANCES,
                        key,
                        f"Остаток должен быть целым числом: {key}",
                        value,
                    )
                    break
                quantities[key] = parsed
            else:
                balances.append(
                    ParsedBalance(
                        row_number=row,
                        name=name,
                        code=code,
                        isin=isin or None,
                        incoming=quantities["incoming"],
                        credited=quantities["credited"],
                        debited=quantities["debited"],
                        outgoing=quantities["outgoing"],
                        planned_outgoing=quantities["planned_outgoing"],
                    )
                )
        return balances

    # ------------------------------------------------------------------
    # Section 4.1 — security descriptions
    # ------------------------------------------------------------------

    def _parse_assets(self) -> list[ParsedAssetInfo]:
        header_row, headers = self._find_header("4.1", _ASSET_REQUIRED_HEADERS)
        assets: list[ParsedAssetInfo] = []
        end = self._section_end("4.1")
        for row in range(header_row + 1, end):
            if self._skip_row(
                row,
                _ASSET_REQUIRED_HEADERS,
                empty=self._is_empty_asset_row(row, headers),
            ):
                continue
            name = self._labeled_text(row, headers, ASSET_COLUMNS["name"])
            code = self._labeled_text(row, headers, ASSET_COLUMNS["code"])
            if not name or not code:
                self._fail_row(
                    row,
                    Section.ASSETS,
                    "name" if not name else "code",
                    "Не указано наименование или код актива",
                )
                continue
            assets.append(
                ParsedAssetInfo(
                    row_number=row,
                    name=name,
                    code=code,
                    isin=self._labeled_text(row, headers, ASSET_COLUMNS["isin"]) or None,
                    state_reg_code=self._labeled_text(row, headers, ASSET_COLUMNS["state_reg_code"])
                    or None,
                    type_text=self._labeled_text(row, headers, ASSET_COLUMNS["type_text"]) or None,
                    issuer=self._labeled_text(row, headers, ASSET_COLUMNS["issuer"]) or None,
                )
            )
        return assets

    def _labeled_text(self, row: int, headers: dict[str, int], label: str) -> str:
        """Read an optional column by its canonical header label."""

        column = headers.get(label)
        if column is None:
            return ""
        return self._grid.text(row, column)

    # ------------------------------------------------------------------
    # Issues
    # ------------------------------------------------------------------

    def _balance_identity_issue(self, row: int, missing_identity: list[str]) -> None:
        self._issues.append(
            ParsedIssue(
                severity="error",
                code=IssueCode.BALANCE_IDENTITY_MISSING,
                section=Section.BALANCES,
                row_number=row,
                message=(
                    "В строке остатков отсутствует "
                    + ("код актива и ISIN" if len(missing_identity) == 2 else missing_identity[0])
                ),
                details={"missing": missing_identity},
            )
        )

    def _fail_row(
        self,
        row: int,
        section: Section,
        field: str,
        message: str,
        value: object = None,
    ) -> None:
        self._issues.append(
            ParsedIssue(
                severity="error",
                code=IssueCode.ROW_INVALID,
                section=section,
                row_number=row,
                message=message,
                details={"field": field, "value": _json_value(value)},
            )
        )


def _is_tbank_broker(original: str) -> bool:
    """Return ``True`` for T-Bank/Tinkoff legal names, including old reports."""

    normalized = original.casefold().replace("ё", "е")
    return _TBANK_BROKER_PATTERN.search(normalized) is not None


def _truncate_note(text: str, limit: int = _NOTE_LIMIT) -> str:
    """Truncate at a word boundary and mark the cut with an ellipsis."""

    if len(text) <= limit:
        return text
    cut = text[: limit - 1]
    space = cut.rfind(" ")
    if space > 0:
        cut = cut[:space]
    cut = cut.rstrip(" ;,.")
    return f"{cut}…"


def _format_commission(commission: ParsedCommission) -> str:
    """Format one fee for the deal note."""

    label = _COMMISSION_LABELS[commission.kind]
    amount = f"{commission.amount}"
    if commission.currency:
        amount = f"{amount} {commission.currency}"
    return f"{label}={amount}"


def _parse_date(value: object) -> date | None:
    """Parse a deal date from text or an Excel date/datetime cell."""

    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return None
        try:
            return datetime.strptime(text, "%d.%m.%Y").date()
        except ValueError:
            return None
    return None


def _parse_time(value: object) -> time | None:
    """Parse a deal time from text or an Excel time/datetime cell."""

    if isinstance(value, datetime):
        return value.time()
    if isinstance(value, time):
        return value
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return None
        for fmt in ("%H:%M:%S", "%H:%M"):
            try:
                return datetime.strptime(text, fmt).time()
            except ValueError:
                continue
    return None


def _parse_int(value: object) -> int | None:
    """Parse a whole number, rejecting fractional quantities."""

    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return int(value) if value.is_integer() else None
    if isinstance(value, Decimal):
        if value.is_finite() and value == value.to_integral_value():
            return int(value)
        return None
    if isinstance(value, str):
        text = value.strip()
        if _INTEGER_PATTERN.fullmatch(text):
            return int(text)
        try:
            decimal_value = Decimal(text)
        except InvalidOperation:
            return None
        if decimal_value.is_finite() and decimal_value == decimal_value.to_integral_value():
            return int(decimal_value)
    return None


def _parse_decimal(value: object, quantum: Decimal) -> Decimal | None:
    """Convert a cell value through ``Decimal(str(value))`` and quantize it."""

    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return None
    else:
        text = str(value)
    try:
        result = Decimal(text).quantize(quantum, rounding=ROUND_HALF_UP)
    except (InvalidOperation, ValueError):
        return None
    return result if result.is_finite() else None


def _identifier(value: object) -> str | None:
    """Return a normalized text identifier for deal and order numbers."""

    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        return str(int(value)) if value.is_integer() else str(value)
    text = " ".join(str(value).split())
    return text or None


def _is_blank(value: object) -> bool:
    """Return ``True`` for a missing or whitespace-only cell."""

    return value is None or (isinstance(value, str) and not value.strip())


def _json_value(value: object) -> object:
    """Make a raw cell value safe to store in an issue's JSON details."""

    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    return str(value)
