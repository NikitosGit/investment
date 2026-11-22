"""A worksheet grid that understands merged cells and page footers.

The broker report is an XLSX with a single wide sheet. Headers are merged over
several columns and every printed page ends with a ``N из 34`` footer, so raw
cell access alone is not enough. :class:`XlsxGrid` exposes a small, read-only
API used by the format-specific parser.
"""

import contextlib
import re
from collections.abc import Callable
from io import BytesIO
from pathlib import Path
from typing import BinaryIO
from zipfile import BadZipFile, ZipFile

from openpyxl import load_workbook
from openpyxl.utils.cell import range_boundaries
from openpyxl.utils.exceptions import InvalidFileException
from openpyxl.workbook.workbook import Workbook
from openpyxl.worksheet.worksheet import Worksheet

from app.providers.broker.errors import BrokerReportError, BrokerReportErrorCode
from app.providers.broker.headers import normalize_header

__all__ = ["XlsxGrid", "XlsxSource"]

type XlsxSource = bytes | bytearray | str | Path | BinaryIO

_FOOTER_PATTERN = re.compile(r"\d+\s+из\s*(?:\d+(?:\.0+)?)?", re.IGNORECASE)
_DIMENSION_PATTERN = re.compile(rb"<dimension\b[^>]*\bref=[\"']([^\"']+)[\"']")
_MERGE_PATTERN = re.compile(rb"<mergeCell\b[^>]*\bref=[\"']([^\"']+)[\"']")

# Limits are deliberately generous for broker reports (the fixture is 658×88)
# but keep a hostile XLSX from allocating billions of cells.
MAX_ROWS = 10_000
MAX_COLUMNS = 256
MAX_MERGED_CELLS = 5_000_000
MAX_MERGED_RANGES = 20_000
_PREFLIGHT_BYTES = 64 * 1024
_MAX_PREFLIGHT_XML_BYTES = 32 * 1024 * 1024
_PREFLIGHT_CHUNK = 64 * 1024


def _normalize(value: object) -> str:
    """Collapse whitespace in a cell value and return plain text."""

    if value is None:
        return ""
    return " ".join(str(value).split())


def _as_workbook_argument(source: XlsxSource) -> str | BinaryIO:
    """Convert bytes-like sources to a stream accepted by ``load_workbook``."""

    if isinstance(source, (bytes, bytearray)):
        return BytesIO(bytes(source))
    if isinstance(source, Path):
        return str(source)
    return source


def _rewind_source(source: XlsxSource) -> None:
    """Rewind a caller-owned stream after the zip preflight consumed it."""

    if isinstance(source, (bytes, bytearray, str, Path)):
        return
    seek = getattr(source, "seek", None)
    if seek is None:
        return
    with contextlib.suppress(OSError, ValueError):
        seek(0)


def _preflight_source_limits(source: XlsxSource) -> None:
    """Reject hostile worksheets by their declared ``dimension`` before loading.

    A 4 KB XLSX can claim ``A1:XFD1048576``; openpyxl would then try to build
    the full grid. Reading only the first part of each worksheet XML is cheap.
    Malformed archives are left to ``load_workbook`` for the unified error.
    """

    argument = _as_workbook_argument(source)
    try:
        with ZipFile(argument) as archive:
            for name in archive.namelist():
                if not (name.startswith("xl/worksheets/") and name.endswith(".xml")):
                    continue
                with archive.open(name) as sheet_xml:
                    head = sheet_xml.read(_PREFLIGHT_BYTES)
                match = _DIMENSION_PATTERN.search(head)
                if match is not None:
                    try:
                        _min_col, _min_row, max_col, max_row = range_boundaries(
                            match.group(1).decode("ascii", "ignore")
                        )
                    except ValueError:
                        pass
                    else:
                        _raise_if_sheet_too_large(max_row, max_col)
                # openpyxl expands merge ranges while loading, so a hostile
                # merge must be rejected before load_workbook as well.
                _preflight_merged_limits(archive, name)
    except (BadZipFile, EOFError, KeyError, OSError, RuntimeError, ValueError):
        # openpyxl will produce the user-facing FILE_INVALID error.
        return


def _preflight_merged_limits(archive: ZipFile, name: str) -> None:
    """Count merge ranges from worksheet XML without loading the workbook."""

    ranges = 0
    cells = 0
    total_bytes = 0
    buffer = b""
    with archive.open(name) as sheet_xml:
        while chunk := sheet_xml.read(_PREFLIGHT_CHUNK):
            total_bytes += len(chunk)
            if total_bytes > _MAX_PREFLIGHT_XML_BYTES:
                raise BrokerReportError(
                    BrokerReportErrorCode.SHEET_TOO_LARGE,
                    "Лист отчёта превышает допустимый размер",
                    details={"xml_bytes": total_bytes},
                )
            buffer += chunk
            last_end = 0
            for match in _MERGE_PATTERN.finditer(buffer):
                last_end = match.end()
                ranges += 1
                try:
                    min_col, min_row, max_col, max_row = range_boundaries(
                        match.group(1).decode("ascii", "ignore")
                    )
                except ValueError:
                    continue
                cells += (max_row - min_row + 1) * (max_col - min_col + 1)
                _raise_if_merged_too_large(ranges, cells)
            buffer = buffer[last_end:] if last_end else buffer[-256:]
    _raise_if_merged_too_large(ranges, cells)


def _raise_if_sheet_too_large(max_row: int, max_column: int) -> None:
    """Raise a path-free error when the worksheet dimensions are too large."""

    if max_row > MAX_ROWS or max_column > MAX_COLUMNS:
        raise BrokerReportError(
            BrokerReportErrorCode.SHEET_TOO_LARGE,
            "Лист отчёта превышает допустимый размер",
            details={"rows": max_row, "columns": max_column},
        )


def _raise_if_merged_too_large(merged_ranges: int, merged_cells: int) -> None:
    """Raise a path-free error when the merge map would be too large."""

    if merged_ranges > MAX_MERGED_RANGES or merged_cells > MAX_MERGED_CELLS:
        raise BrokerReportError(
            BrokerReportErrorCode.SHEET_TOO_LARGE,
            "Слишком большая область объединённых ячеек",
            details={
                "merged_ranges": merged_ranges,
                "merged_cells": merged_cells,
            },
        )


def _validate_worksheet_limits(worksheet: Worksheet) -> None:
    """Check the real size and the merged area without expanding any cell."""

    ranges = list(worksheet.merged_cells.ranges)
    merged_cells = sum(
        (merged_range.max_row - merged_range.min_row + 1)
        * (merged_range.max_col - merged_range.min_col + 1)
        for merged_range in ranges
    )
    _raise_if_sheet_too_large(worksheet.max_row, worksheet.max_column)
    _raise_if_merged_too_large(len(ranges), merged_cells)


class XlsxGrid:
    """Read-only view of one worksheet with merge-aware cell values."""

    def __init__(self, worksheet: Worksheet) -> None:
        self._worksheet = worksheet
        self._merged_values: dict[tuple[int, int], object] = {}
        for merged_range in worksheet.merged_cells.ranges:
            anchor = worksheet.cell(row=merged_range.min_row, column=merged_range.min_col).value
            if anchor is None:
                # An empty merged range carries no information; keeping it in
                # the index would only waste memory.
                continue
            for row in range(merged_range.min_row, merged_range.max_row + 1):
                for column in range(merged_range.min_col, merged_range.max_col + 1):
                    self._merged_values[(row, column)] = anchor

    @classmethod
    def load(cls, source: XlsxSource, *, sheet_name: str | None = None) -> "XlsxGrid":
        """Open ``source`` and select ``sheet_name`` or the only sheet.

        A missing named sheet is tolerated only when the workbook has exactly
        one sheet, which covers re-saved reports with a renamed sheet.
        """

        _preflight_source_limits(source)
        _rewind_source(source)
        try:
            workbook = load_workbook(
                filename=_as_workbook_argument(source),
                data_only=True,
                read_only=False,
            )
        except (
            BadZipFile,
            InvalidFileException,
            KeyError,
            OSError,
            TypeError,
            ValueError,
        ) as exc:
            raise BrokerReportError(
                BrokerReportErrorCode.FILE_INVALID,
                "Не удалось открыть файл отчёта",
                details={"reason": str(exc)},
            ) from exc

        try:
            worksheet = _select_sheet(workbook, sheet_name)
            # Validate before XlsxGrid.__init__ fills the merge index.
            _validate_worksheet_limits(worksheet)
            return cls(worksheet)
        finally:
            # All cell values are already in memory; close the archive even if
            # the sheet selection fails so Windows does not keep the file open.
            workbook.close()

    @property
    def max_row(self) -> int:
        """Number of rows in the selected sheet."""

        return self._worksheet.max_row

    @property
    def max_column(self) -> int:
        """Number of columns in the selected sheet."""

        return self._worksheet.max_column

    def value(self, row: int, column: int) -> object:
        """Return a cell value, propagating the top-left value of merged cells."""

        raw = self._worksheet.cell(row=row, column=column).value
        if raw is not None:
            return raw
        return self._merged_values.get((row, column))

    def text(self, row: int, column: int) -> str:
        """Return a normalized cell value as text."""

        return _normalize(self.value(row, column))

    def row_values(self, row: int) -> tuple[object, ...]:
        """Return raw stored values of the row (no merge propagation)."""

        return tuple(
            self._worksheet.cell(row=row, column=column).value
            for column in range(1, self.max_column + 1)
        )

    def row_text(self, row: int) -> str:
        """Return all non-empty raw values of the row joined into one string."""

        return " ".join(
            text for text in (_normalize(value) for value in self.row_values(row)) if text
        )

    def find_row(
        self,
        predicate: Callable[[int, tuple[object, ...]], bool],
        *,
        start: int = 1,
    ) -> int | None:
        """Return the first row for which ``predicate(row, values)`` is true."""

        for row in range(start, self.max_row + 1):
            if predicate(row, self.row_values(row)):
                return row
        return None

    def section_row(self, prefix: str, *, start: int = 1) -> int | None:
        """Find a section title such as ``"1.1"`` in the first column.

        A trailing period is accepted, so both ``"1.1 Сделки"`` and
        ``"1.1. Сделки"`` are recognized. A bare numeric cell (for example a
        trade number ``"2"``) is not mistaken for the ``"2."`` section.
        """

        base = prefix.rstrip(".")
        for row in range(start, self.max_row + 1):
            title = self.text(row, 1)
            token = title.split(maxsplit=1)[0] if title else ""
            if token.rstrip(".") != base:
                continue
            if "." in token or title.startswith(f"{token}."):
                return row
        return None

    def header_map(self, row_number: int) -> dict[str, int]:
        """Map normalized header labels to their first column index.

        Merged headers are read through :meth:`value`, so a label spanning
        several columns is still visible in every covered column. Keys are
        normalized by :func:`app.providers.broker.headers.normalize_header`.
        """

        headers: dict[str, int] = {}
        for column in range(1, self.max_column + 1):
            label = normalize_header(self.text(row_number, column))
            if label and label not in headers:
                headers[label] = column
        return headers

    def first_empty_after(self, row: int) -> int:
        """Return the first completely empty row after ``row``."""

        for candidate in range(row + 1, self.max_row + 1):
            if not self.row_text(candidate):
                return candidate
        return self.max_row + 1

    def is_footer_row(self, row: int) -> bool:
        """Return ``True`` for page footers such as ``"1 из 34"``."""

        return bool(_FOOTER_PATTERN.fullmatch(self.row_text(row)))


def _select_sheet(workbook: Workbook, sheet_name: str | None) -> Worksheet:
    """Pick the requested sheet, falling back to the only sheet in the book."""

    names = list(workbook.sheetnames)
    if sheet_name in names:
        return workbook[sheet_name]
    if len(names) == 1:
        return workbook[names[0]]
    raise BrokerReportError(
        BrokerReportErrorCode.SHEET_NOT_FOUND,
        "В отчёте не найден нужный лист",
        details={"sheet": sheet_name, "available": names},
    )
