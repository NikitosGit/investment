"""Errors raised while reading and parsing a broker report.

The parser is framework-free, but it uses :class:`~app.core.errors.AppError` so
that the API layer can map parser failures to the unified error payload later.
"""

from enum import StrEnum
from typing import Any

from app.core.errors import AppError

__all__ = ["BrokerReportError", "BrokerReportErrorCode"]


class BrokerReportErrorCode(StrEnum):
    """Stable codes for report-level parse failures."""

    FILE_INVALID = "FILE_INVALID"
    SHEET_TOO_LARGE = "SHEET_TOO_LARGE"
    SHEET_NOT_FOUND = "SHEET_NOT_FOUND"
    SECTION_NOT_FOUND = "SECTION_NOT_FOUND"
    HEADER_NOT_FOUND = "HEADER_NOT_FOUND"
    PERIOD_NOT_FOUND = "PERIOD_NOT_FOUND"
    ROW_INVALID = "ROW_INVALID"


class BrokerReportError(AppError):
    """A report cannot be read or does not match the expected layout.

    Row-level problems are collected in :attr:`ParsedReport.issues` instead;
    this exception is reserved for critical format problems that make the
    whole report unusable.
    """

    def __init__(
        self,
        code: BrokerReportErrorCode | str,
        message: str,
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(code, message, details=details)
