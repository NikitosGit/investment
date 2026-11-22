"""Upload limits shared by the broker import API and CLI (plan §9).

The endpoint and the command line must enforce the same compressed size,
archive part count and decompressed size. Checking the ZIP central directory
before ``openpyxl`` prevents a small workbook with huge expanded members from
exhausting memory.
"""

from io import BytesIO
from zipfile import BadZipFile, ZipFile

from app.core.errors import AppError, ErrorCode

__all__ = [
    "MAX_UNCOMPRESSED_BYTES",
    "MAX_UPLOAD_BYTES",
    "MAX_ZIP_MEMBERS",
    "XLSX_SUFFIX",
    "validate_xlsx_bytes",
]

MAX_UPLOAD_BYTES = 20 * 1024 * 1024
MAX_UNCOMPRESSED_BYTES = 200 * 1024 * 1024
MAX_ZIP_MEMBERS = 10_000
XLSX_SUFFIX = ".xlsx"


def validate_xlsx_bytes(data: bytes) -> None:
    """Reject empty, corrupt or zip-bomb-like workbook bytes early."""

    if not data:
        raise AppError(
            ErrorCode.IMPORT_FILE_INVALID,
            "Загруженный файл пуст",
            status_code=400,
        )

    try:
        with ZipFile(BytesIO(data)) as archive:
            members = archive.infolist()
    except (BadZipFile, OSError, ValueError, NotImplementedError) as error:
        raise AppError(
            ErrorCode.IMPORT_FILE_INVALID,
            "Не удалось открыть файл отчёта",
            status_code=400,
            details={"error_type": type(error).__name__},
        ) from None

    if len(members) > MAX_ZIP_MEMBERS:
        raise _too_large(
            "Архив отчёта содержит слишком много частей",
            members=len(members),
            max_members=MAX_ZIP_MEMBERS,
        )

    uncompressed = sum(info.file_size for info in members)
    if uncompressed > MAX_UNCOMPRESSED_BYTES:
        raise _too_large(
            "Распакованный отчёт больше допустимого размера",
            uncompressed_bytes=uncompressed,
            max_uncompressed_bytes=MAX_UNCOMPRESSED_BYTES,
        )


def _too_large(message: str, **details: int) -> AppError:
    return AppError(
        ErrorCode.IMPORT_FILE_TOO_LARGE,
        message,
        status_code=413,
        details=details,
    )
