"""Golden and robustness tests for the T-Bank broker report parser.

The sanitized 2025 fixture pins every number the import stage relies on:
section counters, deal totals, balances and asset identifiers. Synthetic
workbooks cover the failure paths that the real report does not contain.
"""

import re
import socket
import zipfile
from collections import Counter
from collections.abc import Callable
from datetime import date, datetime, time
from decimal import Decimal
from io import BytesIO
from pathlib import Path

import pytest
from openpyxl import Workbook
from sqlalchemy.orm import Session

from app.core.enums import OperationType, PriceType
from app.providers.broker import (
    ASSET_COLUMNS,
    BALANCE_COLUMNS,
    DEAL_COLUMNS,
    BrokerReportError,
    CommissionKind,
    IssueCode,
    ParsedReport,
    XlsxGrid,
    normalize_header,
    parse_tbank_report,
    resolve_headers,
)
from app.providers.broker.tbank import _truncate_note

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "broker" / "tbank_2025_sanitized.xlsx"
REAL_REPORTS_DIR = Path(__file__).resolve().parents[2] / "broker reports"
REAL_REPORTS = (
    "broker-report-2022-02-01-2022-12-31.xlsx",
    "broker-report-2023-01-01-2023-12-31.xlsx",
    "broker-report-2024-01-01-2024-12-31.xlsx",
    "broker-report-2025-01-01-2025-12-31.xlsx",
    "broker-report-2026-01-01-2026-10-31.xlsx",
)

PERIOD_LINE = "Отчет о сделках и операциях за период 01.01.2025 - 31.12.2025"
BROKER_LINE = "Брокер: АО «ТБанк», ИНН/КПП 7710140679/771301001"
REPORT_DATE_LINE = "Дата расчета: 15.11.2026"

DEAL_HEADERS = list(DEAL_COLUMNS.values())
BALANCE_HEADERS = list(BALANCE_COLUMNS.values())
ASSET_HEADERS = [
    "Наименование актива",
    "Код актива",
    "ISIN",
    "Код государственной регистрации",
    "Тип",
    "Наименование эмитента",
]

DEAL_DEFAULTS: dict[str, object] = {
    "trade_number": "1",
    "order_number": "2",
    "trade_date": "10.01.2025",
    "trade_time": "10:00:00",
    "venue": "ММВБ",
    "side": "Покупка",
    "asset_name": "Тестовая акция",
    "code": "TEST",
    "price": 100.5,
    "price_currency": "RUB",
    "quantity": 2,
    "amount_no_akd": 201.0,
    "akd": 0.0,
    "amount_total": 201.0,
    "settlement_type": "CLR",
    "settlement_currency": "RUB",
    "board": "TQBR",
    "commission_broker": 0.0,
    "commission_broker_currency": "RUB",
    "commission_exchange": 0.0,
    "commission_exchange_currency": "RUB",
    "commission_clearing": 0.0,
    "commission_clearing_currency": "RUB",
}
BALANCE_DEFAULTS: dict[str, object] = {
    "name": "Тестовая акция",
    "code": "TEST",
    "isin": "RU000TEST0001",
    "incoming": 10,
    "credited": 5,
    "debited": 0,
    "outgoing": 15,
    "planned_outgoing": 15,
}
ASSET_DEFAULTS: dict[str, object] = {
    "name": "Тестовая акция",
    "code": "TEST",
    "isin": "RU000TEST0001",
    "state_reg_code": "1-00-00000-A",
    "type_text": "акции обыкн",
    "issuer": "Тестовый эмитент",
}

_DEAL_LABEL_TO_KEY = {label: key for key, label in DEAL_COLUMNS.items()}
_BALANCE_LABEL_TO_KEY = {label: key for key, label in BALANCE_COLUMNS.items()}
_ASSET_LABEL_TO_KEY = {label: key for key, label in ASSET_COLUMNS.items()}


def _values_for(
    headers: list[str], values: dict[str, object], label_to_key: dict[str, str]
) -> list[object]:
    return [values.get(label_to_key[label]) for label in headers]


def _deal_row(overrides: dict[str, object] | None = None) -> list[object]:
    values = {**DEAL_DEFAULTS, **(overrides or {})}
    return _values_for(DEAL_HEADERS, values, _DEAL_LABEL_TO_KEY)


def _balance_row(overrides: dict[str, object] | None = None) -> list[object]:
    values = {**BALANCE_DEFAULTS, **(overrides or {})}
    return _values_for(BALANCE_HEADERS, values, _BALANCE_LABEL_TO_KEY)


def _rows(
    *,
    include_section_1_1: bool = True,
    include_deal_header: bool = True,
    deals: tuple[dict[str, object], ...] = ({},),
    balance_overrides: dict[str, object] | None = None,
    extra_sections: tuple[str, ...] = (),
) -> list[list[object]]:
    """Build a minimal valid report with optional broken pieces."""

    rows: list[list[object]] = [[PERIOD_LINE], [BROKER_LINE], [REPORT_DATE_LINE]]
    if include_section_1_1:
        rows.append(["1.1 Информация о сделках"])
        if include_deal_header:
            rows.append(list(DEAL_HEADERS))
        rows.extend(_deal_row(overrides) for overrides in deals)
    for prefix in extra_sections:
        rows.append([f"{prefix} Пустой раздел"])
    rows.extend(
        [
            ["3.1 Движение по ценным бумагам"],
            list(BALANCE_HEADERS),
            _balance_row(balance_overrides),
            ["4.1 Информация о ценных бумагах"],
            list(ASSET_HEADERS),
            _values_for(ASSET_HEADERS, ASSET_DEFAULTS, _ASSET_LABEL_TO_KEY),
            ["4.2 Прочие инструменты"],
        ]
    )
    return rows


def _xlsx(
    rows: list[list[object]],
    *,
    sheet_name: str = "broker_rep",
    extra_sheets: tuple[str, ...] = (),
) -> bytes:
    """Serialize synthetic rows into an in-memory workbook."""

    workbook = Workbook()
    sheet = workbook.active
    sheet.title = sheet_name
    for row_number, row in enumerate(rows, start=1):
        for column, value in enumerate(row, start=1):
            if value is not None:
                sheet.cell(row=row_number, column=column, value=value)
    for name in extra_sheets:
        workbook.create_sheet(name)
    stream = BytesIO()
    workbook.save(stream)
    return stream.getvalue()


def _row_index(rows: list[list[object]], prefix: str) -> int:
    return next(index for index, row in enumerate(rows) if str(row[0]).startswith(prefix))


def _rewrite_sheet_xml(payload: bytes, transform: Callable[[str], str]) -> bytes:
    """Rewrite ``xl/worksheets/sheet1.xml`` inside a small XLSX payload."""

    output = BytesIO()
    with zipfile.ZipFile(BytesIO(payload)) as source, zipfile.ZipFile(output, "w") as target:
        for item in source.infolist():
            data = source.read(item.filename)
            if item.filename == "xl/worksheets/sheet1.xml":
                data = transform(data.decode("utf-8")).encode("utf-8")
            target.writestr(item, data)
    return output.getvalue()


def _fixture_with_dimension(ref: str) -> bytes:
    def transform(xml: str) -> str:
        return re.sub(
            r'<dimension ref="[^"]+"',
            f'<dimension ref="{ref}"',
            xml,
            count=1,
        )

    return _rewrite_sheet_xml(FIXTURE.read_bytes(), transform)


def _minimal_xlsx(
    *,
    column: int = 1,
    merge_range: str | None = None,
    dimension: str | None = None,
) -> bytes:
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "broker_rep"
    sheet.cell(row=1, column=column, value="x")
    stream = BytesIO()
    workbook.save(stream)
    payload = stream.getvalue()
    if merge_range is None and dimension is None:
        return payload

    def transform(xml: str) -> str:
        if dimension is not None:
            xml = re.sub(
                r'<dimension ref="[^"]+"',
                f'<dimension ref="{dimension}"',
                xml,
                count=1,
            )
        if merge_range is not None:
            xml = xml.replace(
                "</sheetData>",
                (
                    "</sheetData>"
                    f'<mergeCells count="1"><mergeCell ref="{merge_range}"/></mergeCells>'
                ),
            )
        return xml

    return _rewrite_sheet_xml(payload, transform)


def _set_deal_header(rows: list[list[object]], label: str, value: object) -> None:
    header_row = _row_index(rows, "1.1") + 1
    rows[header_row][rows[header_row].index(label)] = value


def _set_balance_cell(rows: list[list[object]], label: str, value: object) -> None:
    title_row = _row_index(rows, "3.1")
    header_row = rows[title_row + 1]
    rows[title_row + 2][header_row.index(label)] = value


@pytest.fixture(scope="module")
def report() -> ParsedReport:
    """Parse the sanitized report once for all read-only assertions."""

    return parse_tbank_report(FIXTURE)


def test_report_header_and_period(report: ParsedReport) -> None:
    assert report.broker == "Т-Банк"
    assert report.broker_raw == ("АО «ТБанк», ИНН/КПП 7710140679/771301001")
    assert report.period_from == date(2025, 1, 1)
    assert report.period_to == date(2025, 12, 31)
    assert report.report_date == date(2026, 11, 15)


def test_deal_counters_and_boards(report: ParsedReport) -> None:
    assert len(report.deals) == 167
    assert report.counts["deals_total"] == 167
    assert report.counts["deals_buy"] == 164
    assert report.counts["deals_sell"] == 3

    assert Counter(deal.side for deal in report.deals) == {
        OperationType.BUY: 164,
        OperationType.SELL: 3,
    }
    assert Counter(deal.board for deal in report.deals) == {
        "TQBR": 133,
        "TQOB": 26,
        "TQTF": 6,
        "TQCB": 1,
        None: 1,
    }
    # Every ticker is traded on exactly one board in this report.
    assert len({deal.code for deal in report.deals}) == 33
    assert Counter(deal.price_currency for deal in report.deals) == {
        PriceType.RUB: 140,
        PriceType.PERCENT: 27,
    }


def test_deal_totals(report: ParsedReport) -> None:
    total = sum((deal.amount_total for deal in report.deals), Decimal("0.00"))
    assert str(total) == "290938.83"
    assert sum(deal.quantity for deal in report.deals) == 10182


def test_first_deal(report: ParsedReport) -> None:
    deal = report.deals[0]

    assert deal.row_number == 10
    assert deal.trade_number == "12005763324"
    assert deal.order_number == "57924143223"
    assert deal.trade_date == date(2025, 1, 13)
    assert deal.trade_time == time(10, 19, 33)
    assert deal.venue == "ММВБ"
    assert deal.side == OperationType.BUY
    assert deal.asset_name == "ИнтерРАОао"
    assert deal.code == "IRAO"
    assert deal.board == "TQBR"
    assert str(deal.price) == "3.783500"
    assert deal.price_currency == PriceType.RUB
    assert deal.quantity == 300
    assert deal.amount_no_akd == Decimal("1135.05")
    assert deal.akd == Decimal("0.00")
    assert deal.amount_total == Decimal("1135.05")
    assert deal.settlement_type == "CLR"
    assert deal.settlement_currency == "RUB"
    assert [commission.kind for commission in deal.commissions] == [
        CommissionKind.BROKER,
        CommissionKind.EXCHANGE,
        CommissionKind.CLEARING,
    ]
    assert [commission.amount for commission in deal.commissions] == [
        Decimal("3.41"),
        Decimal("0.20"),
        Decimal("0.14"),
    ]
    assert deal.note is not None
    assert "Сделка №12005763324" in deal.note
    assert "комиссия брокера=3.41 RUB" in deal.note


def test_last_deal(report: ParsedReport) -> None:
    deal = report.deals[-1]

    assert deal.row_number == 187
    assert deal.trade_number == "15110391609"
    assert deal.trade_date == date(2025, 12, 26)
    assert deal.code == "LKOH"
    assert str(deal.price) == "5729.000000"
    assert deal.quantity == 1
    assert deal.amount_total == Decimal("5729.00")


def test_ignored_section_counters(report: ParsedReport) -> None:
    assert report.counts["unexecuted_1_2"] == 6
    assert report.counts["settled_1_3"] == 0
    assert report.counts["cash_operations_2"] == 266


def test_balances(report: ParsedReport) -> None:
    # The plan estimated 43 rows; the fixture has 42 data rows in 3.1.
    assert len(report.balances) == 42

    balances = {balance.code: balance for balance in report.balances}
    sberp = balances["SBERP"]
    assert (sberp.incoming, sberp.credited, sberp.debited) == (100, 50, 0)
    assert (sberp.outgoing, sberp.planned_outgoing) == (150, 150)
    assert sberp.isin == "RU0009029557"

    hydr = balances["HYDR"]
    assert (hydr.incoming, hydr.credited, hydr.debited) == (4000, 6000, 0)
    assert (hydr.outgoing, hydr.planned_outgoing) == (10000, 10000)

    nvtk = balances["NVTK"]
    assert (nvtk.incoming, nvtk.credited, nvtk.debited) == (17, 3, 0)
    assert (nvtk.outgoing, nvtk.planned_outgoing) == (20, 20)


def test_balance_duplicate_isin_is_preserved(report: ParsedReport) -> None:
    by_isin: dict[str, set[str]] = {}
    for balance in report.balances:
        assert balance.isin is not None
        by_isin.setdefault(balance.isin, set()).add(balance.code)

    assert by_isin["RU000A101X76"] == {"TMOS", "TMOS@"}


def test_assets(report: ParsedReport) -> None:
    # The plan estimated 49 rows; 4.1 contains 43 data rows plus 3 page
    # footers and 3 repeated headers inside the table region.
    assert len(report.assets) == 43

    assets = {asset.code: asset for asset in report.assets}
    nvtk = assets["NVTK"]
    assert nvtk.isin == "RU000A0DKVS5"
    assert nvtk.state_reg_code == "1-02-00268-E"
    assert nvtk.type_text == "акции обыкн"
    assert nvtk.issuer is not None
    assert "НОВАТЭК" in nvtk.issuer

    polyus = next(asset for asset in report.assets if asset.isin == "RU000A108L81")
    assert polyus.name == "Полюс оббП04"
    assert polyus.type_text == "обл прочих рез"
    assert polyus.issuer is not None
    assert "Полюс" in polyus.issuer


def test_asset_duplicate_isin_is_preserved(report: ParsedReport) -> None:
    codes = {asset.code for asset in report.assets if asset.isin == "RU000A0DKVS5"}
    assert codes == {"RU000A0DKVS5", "NVTK"}


def test_fixture_has_only_expected_warning(report: ParsedReport) -> None:
    assert [
        (issue.severity, issue.code, issue.section, issue.row_number) for issue in report.issues
    ] == [("warning", IssueCode.UNEXECUTED_DEALS, "1.2", 189)]
    assert all(issue.code != IssueCode.ROW_INVALID for issue in report.issues)


def test_vnb_rfp_deal_without_board_is_preserved(report: ParsedReport) -> None:
    deal = next(deal for deal in report.deals if deal.row_number == 38)

    assert deal.venue == "ВНБ"
    assert deal.board is None
    assert deal.settlement_type == "RFP"
    assert deal.side == OperationType.BUY
    assert deal.code == "RU000A0DKVS5"
    assert deal.price_currency == PriceType.RUB
    assert deal.amount_total == Decimal("3883.80")
    assert deal.note is not None
    assert "комиссия брокера=11.65 RUB" in deal.note


def test_percent_deal_keeps_currency_and_akd(report: ParsedReport) -> None:
    deal = next(deal for deal in report.deals if deal.trade_number == "12723307856")

    assert deal.row_number == 45
    assert deal.board == "TQCB"
    assert deal.price_currency == PriceType.PERCENT
    assert str(deal.price) == "101.093800"
    assert deal.akd == Decimal("28.17")
    assert deal.amount_no_akd == Decimal("8375.49")
    assert deal.amount_total == Decimal("8403.66")
    assert [commission.amount for commission in deal.commissions] == [
        Decimal("25.13"),
        Decimal("0.41"),
        Decimal("0.30"),
    ]
    assert deal.note is not None
    assert "комиссия клиринга=0.30 RUB" in deal.note


def test_footers_do_not_break_deal_rows(report: ParsedReport) -> None:
    # Page 2 starts after the ``1 из 34`` footer on row 18; the next deal is
    # on row 19 and must be parsed as usual.
    assert any(deal.row_number == 19 for deal in report.deals)
    assert all(deal.row_number != 18 for deal in report.deals)


def test_empty_deal_rows_and_float_footers_are_ignored() -> None:
    rows = _rows(deals=({"trade_number": "1"}, {"trade_number": "2"}))
    title_row = _row_index(rows, "1.1")
    empty_with_stray = [None] * len(DEAL_HEADERS)
    empty_with_stray[-1] = "stray-value"
    footer = [None] * len(DEAL_HEADERS)
    footer[20] = "1 из 13.0"
    rows.insert(title_row + 3, empty_with_stray)
    rows.insert(title_row + 5, footer)

    report = parse_tbank_report(_xlsx(rows))

    assert [deal.trade_number for deal in report.deals] == ["1", "2"]
    assert report.issues == []


def test_empty_balance_and_asset_rows_are_ignored() -> None:
    rows = _rows()
    balance_title = _row_index(rows, "3.1")
    rows.insert(balance_title + 2, [None] * len(BALANCE_HEADERS))
    asset_title = _row_index(rows, "4.1")
    rows.insert(asset_title + 2, [None] * len(ASSET_HEADERS))

    report = parse_tbank_report(_xlsx(rows))

    assert len(report.balances) == 1
    assert len(report.assets) == 1
    assert report.issues == []


def test_partial_deal_row_still_produces_issue() -> None:
    payload = _xlsx(_rows(deals=({"trade_number": None, "code": "TEST"},)))

    report = parse_tbank_report(payload)

    assert report.deals == []
    assert [
        (issue.code, issue.section, issue.row_number, issue.details["field"])
        for issue in report.issues
    ] == [(IssueCode.ROW_INVALID, "1.1", 6, "trade_number")]


def test_partial_asset_row_still_produces_issue() -> None:
    rows = _rows()
    asset_title = _row_index(rows, "4.1")
    header_row = rows[asset_title + 1]
    rows[asset_title + 2][header_row.index("Код актива")] = None

    report = parse_tbank_report(_xlsx(rows))

    assert report.assets == []
    assert [
        (issue.code, issue.section, issue.row_number, issue.details["field"])
        for issue in report.issues
    ] == [(IssueCode.ROW_INVALID, "4.1", 12, "code")]


@pytest.mark.parametrize("filename", REAL_REPORTS)
def test_real_reports_have_no_false_row_issues(filename: str) -> None:
    path = REAL_REPORTS_DIR / filename
    if not path.exists():
        pytest.skip(f"local real report is not available: {filename}")

    report = parse_tbank_report(path)

    assert report.counts["deals_total"] > 0
    assert [issue for issue in report.issues if issue.code == IssueCode.ROW_INVALID] == []
    assert [issue for issue in report.issues if issue.severity == "error"] == []


def test_grid_is_merge_aware_and_skips_footers() -> None:
    grid = XlsxGrid.load(FIXTURE)

    assert grid.section_row("1.1") == 8
    assert grid.section_row("1.1.") == 8
    assert grid.section_row("3.1") == 490
    # ``Количество`` is merged over AA9:AB9; the value must be visible in both.
    assert grid.value(9, 27) == "Количество"
    assert grid.value(9, 28) == "Количество"

    headers = grid.header_map(9)
    assert headers[normalize_header("Номер сделки")] == 1
    assert headers[normalize_header("Количество")] == 27
    assert headers[normalize_header("Сумма сделки")] == 35
    assert headers[normalize_header("Режим торгов")] == 84

    assert grid.is_footer_row(18)
    assert not grid.is_footer_row(10)
    assert grid.first_empty_after(9) == 188


def test_header_aliases_are_resolved() -> None:
    headers = {"тип сделки": 16, "код бумаги": 20, "isin код": 21}

    resolved = resolve_headers(headers, ("Вид сделки", "Код актива", "ISIN"))

    assert resolved == {"Вид сделки": 16, "Код актива": 20, "ISIN": 21}


def test_forged_dimension_is_rejected_before_loading() -> None:
    payload = _fixture_with_dimension("A1:XFD1048576")

    with pytest.raises(BrokerReportError) as error:
        XlsxGrid.load(payload)

    assert error.value.code == "SHEET_TOO_LARGE"
    assert error.value.details == {"rows": 1048576, "columns": 16384}
    assert "sheet1.xml" not in error.value.message


def test_actual_sheet_size_is_checked_when_dimension_lies() -> None:
    payload = _minimal_xlsx(column=300, dimension="A1:A1")

    with pytest.raises(BrokerReportError) as error:
        XlsxGrid.load(payload)

    assert error.value.code == "SHEET_TOO_LARGE"
    assert error.value.details == {"rows": 1, "columns": 300}


def test_huge_merged_range_is_rejected_after_loading() -> None:
    payload = _minimal_xlsx(merge_range="A1:ZZ100000")

    with pytest.raises(BrokerReportError) as error:
        XlsxGrid.load(payload)

    assert error.value.code == "SHEET_TOO_LARGE"
    assert error.value.details["merged_ranges"] == 1
    assert error.value.details["merged_cells"] == 702 * 100_000


def test_aliased_deal_and_section_headers_are_accepted() -> None:
    rows = _rows()
    _set_deal_header(rows, "Вид сделки", "Тип сделки")
    _set_deal_header(rows, "Код актива", "Код бумаги")
    rows[_row_index(rows, "1.1")] = ["1.1. Информация о сделках"]

    report = parse_tbank_report(_xlsx(rows))

    assert len(report.deals) == 1
    assert report.deals[0].side == OperationType.BUY
    assert report.deals[0].code == "TEST"


def test_broken_file_is_rejected() -> None:
    with pytest.raises(BrokerReportError) as error:
        parse_tbank_report(b"this is not an xlsx archive")

    assert error.value.code == "FILE_INVALID"


def test_missing_sheet_is_rejected() -> None:
    payload = _xlsx(_rows(), sheet_name="other", extra_sheets=("second",))

    with pytest.raises(BrokerReportError) as error:
        parse_tbank_report(payload)

    assert error.value.code == "SHEET_NOT_FOUND"
    assert error.value.details["available"] == ["other", "second"]


def test_single_sheet_is_used_when_name_differs() -> None:
    payload = _xlsx(_rows(), sheet_name="renamed")

    report = parse_tbank_report(payload)

    assert len(report.deals) == 1
    assert len(report.balances) == 1
    assert len(report.assets) == 1


def test_missing_section_1_1_is_rejected() -> None:
    payload = _xlsx(_rows(include_section_1_1=False))

    with pytest.raises(BrokerReportError) as error:
        parse_tbank_report(payload)

    assert error.value.code == "SECTION_NOT_FOUND"
    assert error.value.details["section"] == "1.1"


def test_missing_deal_header_is_rejected() -> None:
    payload = _xlsx(_rows(include_deal_header=False))

    with pytest.raises(BrokerReportError) as error:
        parse_tbank_report(payload)

    assert error.value.code == "HEADER_NOT_FOUND"
    assert error.value.details["section"] == "1.1"


def test_missing_balance_isin_header_is_rejected() -> None:
    rows = _rows()
    title_row = _row_index(rows, "3.1")
    header_row = rows[title_row + 1]
    header_row[header_row.index("ISIN")] = None

    with pytest.raises(BrokerReportError) as error:
        parse_tbank_report(_xlsx(rows))

    assert error.value.code == "HEADER_NOT_FOUND"
    assert error.value.details["section"] == "3.1"


def test_missing_period_is_rejected() -> None:
    rows = _rows()
    rows[0] = ["Отчет о сделках и операциях"]

    with pytest.raises(BrokerReportError) as error:
        parse_tbank_report(_xlsx(rows))

    assert error.value.code == "PERIOD_NOT_FOUND"


@pytest.mark.parametrize(
    ("overrides", "field"),
    [
        ({"side": "Обмен"}, "side"),
        ({"quantity": 1.5}, "quantity"),
        ({"quantity": 0}, "quantity"),
        ({"trade_date": "31.02.2025"}, "trade_date"),
        ({"price": "nan"}, "price"),
        ({"price": "Infinity"}, "price"),
        ({"price": ""}, "price"),
        ({"price": "abc"}, "price"),
        ({"price": 0}, "price"),
        ({"quantity": "nan"}, "quantity"),
        ({"amount_total": ""}, "amount_total"),
        ({"amount_total": "abc"}, "amount_total"),
        ({"amount_total": "NaN"}, "amount_total"),
        ({"amount_total": "Infinity"}, "amount_total"),
    ],
)
def test_invalid_deal_rows_become_issues(overrides: dict[str, object], field: str) -> None:
    payload = _xlsx(_rows(deals=(overrides,)))

    report = parse_tbank_report(payload)

    assert report.deals == []
    assert report.counts["deals_total"] == 0
    assert [
        (issue.severity, issue.code, issue.section, issue.row_number, issue.details["field"])
        for issue in report.issues
    ] == [("error", IssueCode.ROW_INVALID, "1.1", 6, field)]


def test_parser_continues_after_invalid_deal_row() -> None:
    payload = _xlsx(
        _rows(
            deals=(
                {"trade_number": "1"},
                {"trade_number": "2", "side": "Обмен"},
                {"trade_number": "3"},
            )
        )
    )

    report = parse_tbank_report(payload)

    assert [deal.trade_number for deal in report.deals] == ["1", "3"]
    assert report.counts["deals_total"] == 2
    assert [(issue.code, issue.row_number) for issue in report.issues] == [
        (IssueCode.ROW_INVALID, 7)
    ]


@pytest.mark.parametrize(
    "broker_name",
    [
        "ТБанк",
        "Т-Банк",
        "АО «ТБанк»",
        "Тинькофф",
        "Тинькофф Банк",
        "Tinkoff",
        "TCS",
        "АО «Тинькофф Банк»",
    ],
)
def test_known_broker_variants_are_normalized(broker_name: str) -> None:
    rows = _rows()
    raw = f"{broker_name}, ИНН/КПП 7710140679/771301001"
    rows[1][0] = f"Брокер: {raw}"

    report = parse_tbank_report(_xlsx(rows))

    assert report.broker == "Т-Банк"
    assert report.broker_raw == raw
    assert all(issue.code != IssueCode.BROKER_UNKNOWN for issue in report.issues)


def test_unknown_broker_is_reported_without_substitution() -> None:
    rows = _rows()
    raw = "АО «Другой банк», ИНН/КПП 0000000000/000000001"
    rows[1][0] = f"Брокер: {raw}"

    report = parse_tbank_report(_xlsx(rows))

    assert report.broker == raw
    assert report.broker_raw == raw
    assert [
        (issue.severity, issue.code, issue.section, issue.details["broker"])
        for issue in report.issues
    ] == [("warning", IssueCode.BROKER_UNKNOWN, "header", raw)]
    assert len(report.deals) == 1


def test_broker_marker_does_not_match_inside_another_name() -> None:
    rows = _rows()
    raw = "АО «Небанк ТБанковский», ИНН/КПП 0000000000/000000001"
    rows[1][0] = f"Брокер: {raw}"

    report = parse_tbank_report(_xlsx(rows))

    assert report.broker == raw
    assert any(issue.code == IssueCode.BROKER_UNKNOWN for issue in report.issues)


def test_non_rub_settlement_currency_is_flagged_but_kept() -> None:
    payload = _xlsx(_rows(deals=({"settlement_currency": "USD"},)))

    report = parse_tbank_report(payload)

    assert len(report.deals) == 1
    assert report.deals[0].settlement_currency == "USD"
    assert [
        (issue.severity, issue.code, issue.row_number, issue.details["value"])
        for issue in report.issues
    ] == [
        (
            "warning",
            IssueCode.SETTLEMENT_CURRENCY_UNSUPPORTED,
            6,
            "USD",
        )
    ]


@pytest.mark.parametrize(
    ("field", "expected_code", "expected_isin"),
    [
        ("code", "", "RU000TEST0001"),
        ("isin", "TEST", None),
    ],
)
def test_balance_with_partial_identity_is_kept(
    field: str, expected_code: str, expected_isin: str | None
) -> None:
    payload = _xlsx(_rows(balance_overrides={field: None}))

    report = parse_tbank_report(payload)

    assert len(report.balances) == 1
    balance = report.balances[0]
    assert balance.code == expected_code
    assert balance.isin == expected_isin
    assert [
        (
            issue.severity,
            issue.code,
            issue.section,
            issue.row_number,
            issue.details["missing"],
        )
        for issue in report.issues
    ] == [("error", IssueCode.BALANCE_IDENTITY_MISSING, "3.1", 9, [field])]


def test_balance_without_code_and_isin_is_skipped_with_issue() -> None:
    payload = _xlsx(_rows(balance_overrides={"code": None, "isin": None}))

    report = parse_tbank_report(payload)

    assert report.balances == []
    assert [
        (
            issue.severity,
            issue.code,
            issue.section,
            issue.row_number,
            issue.details["missing"],
        )
        for issue in report.issues
    ] == [("error", IssueCode.BALANCE_IDENTITY_MISSING, "3.1", 9, ["code", "isin"])]


def test_blank_balance_movements_are_zero() -> None:
    payload = _xlsx(
        _rows(
            balance_overrides={
                "credited": None,
                "debited": "",
                "planned_outgoing": None,
            }
        )
    )

    report = parse_tbank_report(payload)

    assert len(report.balances) == 1
    balance = report.balances[0]
    assert (balance.incoming, balance.credited, balance.debited) == (10, 0, 0)
    assert (balance.outgoing, balance.planned_outgoing) == (15, 0)


def test_empty_ignored_sections_do_not_fail_the_report() -> None:
    payload = _xlsx(_rows(extra_sections=("1.2", "1.3")))

    report = parse_tbank_report(payload)

    assert report.counts["unexecuted_1_2"] == 0
    assert report.counts["settled_1_3"] == 0
    section_warnings = [(issue.code, issue.section) for issue in report.issues]
    assert section_warnings == [
        (IssueCode.SECTION_EMPTY, "1.2"),
        (IssueCode.SECTION_EMPTY, "1.3"),
    ]
    assert len(report.deals) == 1


def test_trade_time_accepts_excel_datetime_cell() -> None:
    payload = _xlsx(_rows(deals=({"trade_time": datetime(2025, 1, 10, 10, 5, 30)},)))

    report = parse_tbank_report(payload)

    assert report.deals[0].trade_time == time(10, 5, 30)


def test_invalid_deal_time_is_warning_and_deal_is_kept() -> None:
    payload = _xlsx(_rows(deals=({"trade_time": "25:99"},)))

    report = parse_tbank_report(payload)

    assert len(report.deals) == 1
    assert report.deals[0].trade_time is None
    assert [
        (issue.severity, issue.code, issue.row_number, issue.details["value"])
        for issue in report.issues
    ] == [("warning", IssueCode.TRADE_TIME_INVALID, 6, "25:99")]


def test_invalid_commission_is_warning_and_deal_is_kept() -> None:
    payload = _xlsx(_rows(deals=({"commission_broker": "abc"},)))

    report = parse_tbank_report(payload)

    assert len(report.deals) == 1
    deal = report.deals[0]
    assert all(commission.kind != CommissionKind.BROKER for commission in deal.commissions)
    assert deal.note is None
    assert [
        (
            issue.severity,
            issue.code,
            issue.row_number,
            issue.details["field"],
        )
        for issue in report.issues
    ] == [("warning", IssueCode.COMMISSION_INVALID, 6, "commission_broker")]


def test_workbook_is_closed_on_success_and_sheet_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    closed: list[bool] = []
    original_close = Workbook.close

    def spy(workbook: Workbook) -> None:
        closed.append(True)
        original_close(workbook)

    monkeypatch.setattr(Workbook, "close", spy)

    grid = XlsxGrid.load(FIXTURE)
    assert grid.max_row == 658
    assert closed == [True]

    payload = _xlsx(_rows(), sheet_name="other", extra_sheets=("second",))
    with pytest.raises(BrokerReportError):
        XlsxGrid.load(payload)
    assert closed == [True, True]


def test_note_truncation_ends_with_ellipsis_at_word_boundary() -> None:
    note = _truncate_note("Сделка №1; " + "комиссия " * 200)

    assert len(note) <= 500
    assert note.endswith("…")
    assert note.split()[-1] == "комиссия…"


def test_parser_stays_offline_and_does_not_touch_database(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def forbidden(*_args: object, **_kwargs: object) -> None:
        raise AssertionError("parser must not use network or database sessions")

    monkeypatch.setattr(socket.socket, "connect", forbidden)
    monkeypatch.setattr(socket, "create_connection", forbidden)
    monkeypatch.setattr(Session, "add", forbidden)
    monkeypatch.setattr(Session, "commit", forbidden)

    report = parse_tbank_report(FIXTURE)

    assert report.counts["deals_total"] == 167
