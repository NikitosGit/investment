"""Broker report import endpoints (plan §9).

The preview is strictly read-only: it parses the uploaded workbook and runs the
preview service, which never writes to the database or the network. The commit
reuses the same decision table and writes everything in one service
transaction. A client-provided SHA-256 protects against the file being replaced
between preview and commit.
"""

import hashlib
import logging
from typing import Annotated, NoReturn

from fastapi import APIRouter, File, Form, UploadFile

from app.api.deps import DbSession, MoexDep
from app.core.errors import AppError, ErrorCode
from app.providers.broker import (
    BrokerReportError,
    BrokerReportErrorCode,
    ParsedReport,
    parse_tbank_report,
)
from app.schemas.broker_import import BrokerImportCommitOut, BrokerImportPreviewOut
from app.services.broker_import_asset_map import parse_asset_map, validate_asset_map_ids
from app.services.broker_import_service import build_preview, commit_import
from app.services.broker_import_upload import (
    MAX_UPLOAD_BYTES,
    XLSX_SUFFIX,
    validate_xlsx_bytes,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/imports", tags=["imports"])

_ROW_LEVEL_CODES = frozenset(
    (
        BrokerReportErrorCode.ROW_INVALID,
        BrokerReportErrorCode.SHEET_NOT_FOUND,
        BrokerReportErrorCode.SECTION_NOT_FOUND,
        BrokerReportErrorCode.HEADER_NOT_FOUND,
        BrokerReportErrorCode.PERIOD_NOT_FOUND,
    )
)
_SAFE_DETAIL_KEYS = ("row", "row_number", "section", "code", "sheet", "columns", "available")


@router.post(
    "/broker/preview",
    response_model=BrokerImportPreviewOut,
    summary="Предпросмотр импорта брокерского отчёта",
)
def preview_broker_import(
    session: DbSession,
    file: Annotated[UploadFile, File(description="XLSX-отчёт брокера")],
    asset_map: Annotated[
        str | None,
        Form(description='JSON-объект ручного маппинга кодов: {"CODE": 123}'),
    ] = None,
) -> BrokerImportPreviewOut:
    """Parse a report and return a read-only preview with its SHA-256."""

    mapping = validate_asset_map_ids(session, parse_asset_map(asset_map))
    data = _read_upload(file)
    report = _parse_report(data)
    preview = build_preview(session, report, asset_map=mapping)
    return BrokerImportPreviewOut.from_preview(
        preview,
        sha256=hashlib.sha256(data).hexdigest(),
    )


@router.post(
    "/broker/commit",
    response_model=BrokerImportCommitOut,
    summary="Импортировать сделки из брокерского отчёта",
)
def commit_broker_import(
    session: DbSession,
    client: MoexDep,
    file: Annotated[UploadFile, File(description="XLSX-отчёт брокера")],
    asset_map: Annotated[
        str | None,
        Form(description='JSON-объект ручного маппинга кодов: {"CODE": 123}'),
    ] = None,
    allow_skips: Annotated[bool, Form()] = False,
    accept_mismatches: Annotated[bool, Form()] = False,
    expected_sha256: Annotated[str | None, Form()] = None,
) -> BrokerImportCommitOut:
    """Import a report in one transaction, optionally verifying its SHA-256."""

    mapping = validate_asset_map_ids(session, parse_asset_map(asset_map))
    data = _read_upload(file)
    digest = hashlib.sha256(data).hexdigest()
    if expected_sha256 and expected_sha256.strip().lower() != digest:
        raise AppError(
            ErrorCode.IMPORT_CONFLICT,
            "Файл отчёта изменился после предпросмотра: импорт отменён",
            status_code=409,
            details={"expected_sha256": expected_sha256.strip(), "actual_sha256": digest},
        )
    report = _parse_report(data)
    result = commit_import(
        session,
        report,
        client=client,
        asset_map=mapping,
        allow_skips=allow_skips,
        accept_mismatches=accept_mismatches,
    )
    return BrokerImportCommitOut.from_result(result)


# --------------------------------------------------------------------- uploads


def _read_upload(file: UploadFile) -> bytes:
    """Validate the upload and return its bytes, never exceeding the limit."""

    filename = (file.filename or "").strip()
    if not filename.lower().endswith(XLSX_SUFFIX):
        raise AppError(
            ErrorCode.IMPORT_FILE_INVALID,
            "Поддерживаются только файлы .xlsx",
            status_code=400,
            details={"filename": filename},
        )

    if file.size is not None and file.size > MAX_UPLOAD_BYTES:
        raise _too_large(file.size)

    file.file.seek(0)
    data = file.file.read(MAX_UPLOAD_BYTES + 1)
    if len(data) > MAX_UPLOAD_BYTES:
        raise _too_large(len(data))
    validate_xlsx_bytes(data)
    return data


def _too_large(size: int) -> AppError:
    return AppError(
        ErrorCode.IMPORT_FILE_TOO_LARGE,
        "Файл отчёта больше 20 МБ",
        status_code=413,
        details={"max_bytes": MAX_UPLOAD_BYTES, "size_bytes": size},
    )


# ---------------------------------------------------------------------- parser


def _parse_report(data: bytes) -> ParsedReport:
    """Parse the workbook, translating format errors into safe API errors."""

    try:
        return parse_tbank_report(data)
    except BrokerReportError as error:
        _raise_report_error(error)
    except Exception as error:  # pragma: no cover - defensive boundary
        logger.exception("Unexpected broker report parse failure")
        raise AppError(
            ErrorCode.IMPORT_FILE_INVALID,
            "Не удалось прочитать файл отчёта",
            status_code=400,
            details={"error_type": type(error).__name__},
        ) from None


def _raise_report_error(error: BrokerReportError) -> NoReturn:
    """Map parser codes to safe HTTP statuses and details."""

    code = (
        ErrorCode.IMPORT_FILE_INVALID
        if error.code == BrokerReportErrorCode.FILE_INVALID
        else str(error.code)
    )
    status_code = 422 if str(error.code) in _ROW_LEVEL_CODES else 400
    details = {
        ("row" if key == "row_number" else key): error.details[key]
        for key in _SAFE_DETAIL_KEYS
        if key in error.details
    }
    raise AppError(
        code,
        error.message,
        status_code=status_code,
        details=details,
    ) from None
