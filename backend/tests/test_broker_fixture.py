"""Integrity and privacy checks for the sanitized broker report fixture.

The fixture is a re-saved copy of a real T-Bank report. These tests pin the
layout facts from the plan (§2), so a truncated, shifted or partially
resanitized fixture fails before parser golden files are generated. Section
rows are discovered by title instead of hardcoded indices wherever possible.
"""

import hashlib
import re
import zipfile
from collections import Counter
from decimal import Decimal
from pathlib import Path
from xml.etree import ElementTree

from openpyxl import load_workbook
from openpyxl.worksheet.worksheet import Worksheet

from app.providers.broker.headers import DEAL_COLUMNS

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "broker" / "tbank_2025_sanitized.xlsx"

# Section titles start with these prefixes in the 2025 T-Bank layout.
SECTION_PREFIXES = ("1.1", "1.2", "1.3", "2.", "3.1", "4.1")
# Facts from plan §2; update with the fixture if the source report changes.
SECTION_ROWS = (8, 189, 198, 202, 490, 547)
BUY = "Покупка"
SELL = "Продажа"
HEADERS = (
    DEAL_COLUMNS["trade_number"],
    DEAL_COLUMNS["trade_date"],
    DEAL_COLUMNS["side"],
    DEAL_COLUMNS["code"],
    DEAL_COLUMNS["quantity"],
    DEAL_COLUMNS["amount_total"],
    DEAL_COLUMNS["board"],
)
# The original investor value is not stored here. Only its SHA-256 is kept;
# XML text is tokenized so the check stays case-insensitive without an open
# literal in the repository. The fixture itself is a placeholder: the real
# report was never committed (only this sanitized copy from stage 0).
ORIGINAL_INVESTOR_SHA256 = "918d04eb5d3eeab4305518c541c9734f993d780039bdb6b89a40d96a1b02365b"
XML_TOKEN_PATTERN = re.compile(r"[0-9A-Za-zА-Яа-яЁё]+")
CORE_METADATA_TAGS = (
    "dc:creator",
    "cp:lastModifiedBy",
    "dc:title",
    "dc:subject",
    "dc:description",
    "cp:keywords",
    "cp:category",
)
APP_PROPERTIES_NS = "{http://schemas.openxmlformats.org/officeDocument/2006/extended-properties}"


def _text(value: object) -> str:
    """Collapse whitespace in a cell or header value."""

    return " ".join(str(value).split()) if value is not None else ""


def _section_rows(sheet: Worksheet) -> list[tuple[int, str]]:
    """Return section rows in document order, matched by their visible prefix."""

    found: list[tuple[int, str]] = []
    for row in range(1, sheet.max_row + 1):
        title = _text(sheet.cell(row=row, column=1).value)
        for prefix in SECTION_PREFIXES:
            if title == prefix or title.startswith(f"{prefix} "):
                found.append((row, prefix))
                break
    return found


def _header_columns(sheet: Worksheet, row: int) -> dict[str, int]:
    """Map normalized header labels to columns on the section header row."""

    columns: dict[str, int] = {}
    for cell in sheet[row]:
        label = _text(cell.value)
        if label in HEADERS and label not in columns:
            columns[label] = cell.column
    assert set(columns) == set(HEADERS), f"missing headers: {set(HEADERS) - set(columns)}"
    return columns


def _deals(sheet: Worksheet, sections: dict[str, int]) -> list[dict[str, object]]:
    """Extract deal rows from section 1.1 without hardcoded row numbers."""

    header_row = sections["1.1"] + 1
    columns = _header_columns(sheet, header_row)
    end_row = sections["1.2"] - 1

    deals: list[dict[str, object]] = []
    for row in range(header_row + 1, end_row + 1):
        trade_number = sheet.cell(row=row, column=columns["Номер сделки"]).value
        trade_type = _text(sheet.cell(row=row, column=columns["Вид сделки"]).value)
        if trade_number is None or trade_type not in (BUY, SELL):
            continue
        deals.append(
            {
                "trade_number": str(trade_number),
                "date": _text(sheet.cell(row=row, column=columns["Дата заключения"]).value),
                "type": trade_type,
                "code": _text(sheet.cell(row=row, column=columns["Код актива"]).value),
                "quantity": int(sheet.cell(row=row, column=columns["Количество"]).value),
                "amount": Decimal(str(sheet.cell(row=row, column=columns["Сумма сделки"]).value)),
                "board": sheet.cell(row=row, column=columns["Режим торгов"]).value,
            }
        )
    return deals


def test_fixture_has_the_expected_sheet_and_dimensions() -> None:
    workbook = load_workbook(FIXTURE)

    assert workbook.sheetnames == ["broker_rep"]
    sheet = workbook["broker_rep"]
    assert sheet.max_row == 658
    assert sheet.max_column == 88
    assert len(sheet.merged_cells.ranges) == 8083


def test_fixture_keeps_all_report_sections_in_order() -> None:
    sheet = load_workbook(FIXTURE)["broker_rep"]

    found = _section_rows(sheet)
    assert [prefix for _, prefix in found] == list(SECTION_PREFIXES)
    assert [row for row, _ in found] == list(SECTION_ROWS)


def test_fixture_section_1_1_has_the_expected_deals() -> None:
    sheet = load_workbook(FIXTURE)["broker_rep"]
    sections = {prefix: row for row, prefix in _section_rows(sheet)}

    deals = _deals(sheet, sections)
    assert len(deals) == 167
    assert Counter(deal["type"] for deal in deals) == {BUY: 164, SELL: 3}
    assert Counter(deal["board"] for deal in deals) == {
        "TQBR": 133,
        "TQOB": 26,
        "TQTF": 6,
        "TQCB": 1,
        None: 1,
    }
    assert len({deal["code"] for deal in deals}) == 33

    assert sum((deal["amount"] for deal in deals), Decimal(0)) == Decimal("290938.83")
    assert sum(int(deal["quantity"]) for deal in deals) == 10182

    assert deals[0] == {
        "trade_number": "12005763324",
        "date": "13.01.2025",
        "type": BUY,
        "code": "IRAO",
        "quantity": 300,
        "amount": Decimal("1135.05"),
        "board": "TQBR",
    }
    assert deals[-1] == {
        "trade_number": "15110391609",
        "date": "26.12.2025",
        "type": BUY,
        "code": "LKOH",
        "quantity": 1,
        "amount": Decimal("5729"),
        "board": "TQBR",
    }


def test_fixture_document_properties_are_cleared() -> None:
    # The XML parts are authoritative: openpyxl invents a default
    # ``creator="openpyxl"`` when reading a file that has no such tag.
    with zipfile.ZipFile(FIXTURE) as archive:
        core = archive.read("docProps/core.xml").decode("utf-8")
        app = archive.read("docProps/app.xml")

    for tag in CORE_METADATA_TAGS:
        assert tag not in core

    app_root = ElementTree.fromstring(app)
    assert app_root.find(f"{APP_PROPERTIES_NS}Company") is None
    assert app_root.find(f"{APP_PROPERTIES_NS}Manager") is None


def _token_hashes(text: str) -> set[str]:
    """Hash every word/token so no PII literal is needed for comparison."""

    return {
        hashlib.sha256(token.casefold().encode("utf-8")).hexdigest()
        for token in XML_TOKEN_PATTERN.findall(text)
    }


def test_fixture_xml_parts_contain_no_investor_pii() -> None:
    with zipfile.ZipFile(FIXTURE) as archive:
        parts = [
            name
            for name in archive.namelist()
            if name.endswith(".xml") and (name.startswith("xl/") or name.startswith("docProps/"))
        ]
        assert {"docProps/core.xml", "docProps/app.xml"} <= set(parts)
        assert any(name.startswith("xl/worksheets/") for name in parts)
        # The scanner covers sharedStrings.xml and app.xml Company/Manager too,
        # because both live under the same XML prefixes.
        shared_strings = "xl/sharedStrings.xml"
        if shared_strings in archive.namelist():
            assert shared_strings in parts

        leaked_parts = [
            name
            for name in parts
            if ORIGINAL_INVESTOR_SHA256
            in _token_hashes(archive.read(name).decode("utf-8", "ignore"))
        ]

    assert leaked_parts == []


def test_fixture_has_only_the_anonymized_investor_line() -> None:
    sheet = load_workbook(FIXTURE)["broker_rep"]

    investor_cells = [
        (cell.coordinate, cell.value)
        for row in sheet.iter_rows()
        for cell in row
        if isinstance(cell.value, str) and "Инвестор:" in cell.value
    ]

    assert investor_cells == [("A5", "Инвестор: Тестовый инвестор")]
