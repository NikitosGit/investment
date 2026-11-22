"""Preview and import a broker report from the command line (plan §9).

Usage::

    python -m app.scripts.import_broker_report <file> [--preview|--commit]
        [--asset-map JSON_OR_PATH] [--allow-skips] [--accept-mismatches] [--json]

``--preview`` is the default and never writes to the database. ``--commit``
creates a :class:`~app.db.session.SessionLocal` session and a MOEX client and
runs the transactional import service. ``--asset-map`` accepts either an inline
JSON object ``{"CODE": 123}`` or a path to a UTF-8 JSON file with that shape.

Exit codes:

* ``0`` — a preview that is ready to commit, or a successful import;
* ``1`` — the file, the report or the database could not be processed;
* ``2`` — the preview is not ready to commit or there is nothing to import.
"""

import argparse
import hashlib
import json
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from app.core.config import get_settings
from app.core.errors import AppError, ErrorCode
from app.db.session import SessionLocal
from app.providers.broker import BrokerReportError, ParsedReport, parse_tbank_report
from app.providers.moex.client import MoexClient
from app.schemas.broker_import import BrokerImportCommitOut, BrokerImportPreviewOut
from app.services.broker_import_asset_map import (
    MAX_ASSET_MAP_CHARS,
    parse_asset_map,
    validate_asset_map_ids,
)
from app.services.broker_import_service import build_preview, commit_import
from app.services.broker_import_upload import (
    MAX_UPLOAD_BYTES,
    XLSX_SUFFIX,
    validate_xlsx_bytes,
)

EXIT_OK = 0
EXIT_ERROR = 1
EXIT_NOT_READY = 2


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m app.scripts.import_broker_report",
        description="Предпросмотр и импорт сделок из брокерского отчёта Т-Банка (XLSX).",
    )
    parser.add_argument("file", type=Path, help="путь к .xlsx-отчёту")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--preview",
        action="store_true",
        help="только построить предпросмотр (по умолчанию)",
    )
    mode.add_argument(
        "--commit",
        action="store_true",
        help="импортировать сделки в базу одной транзакцией",
    )
    parser.add_argument(
        "--asset-map",
        metavar="JSON_OR_PATH",
        help='JSON-объект {"CODE": 123} или путь к JSON-файлу с ручным маппингом',
    )
    parser.add_argument(
        "--allow-skips",
        action="store_true",
        help="пропускать строки сделок с ошибками",
    )
    parser.add_argument(
        "--accept-mismatches",
        action="store_true",
        help="подтвердить расхождения остатков и корпоративные действия",
    )
    parser.add_argument(
        "--expected-sha256",
        metavar="HEX",
        help="ожидаемый SHA-256 файла (защита от подмены между preview и commit)",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        dest="as_json",
        help="машиночитаемый вывод в stdout (ошибки — в stderr)",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """Run the command and return a process exit code."""

    args = _build_parser().parse_args(argv)
    try:
        asset_map = _load_asset_map(args.asset_map)
        data = _read_report(args.file)
        sha256 = hashlib.sha256(data).hexdigest()
        _check_expected_sha256(args.expected_sha256, sha256)
        report = parse_tbank_report(data)

        if args.commit:
            return _commit(report, asset_map, args)
        return _preview(report, asset_map, sha256, as_json=args.as_json)
    except BrokerReportError as error:
        return _fail(error.code, error.message, error.details, as_json=args.as_json)
    except AppError as error:
        return _fail(error.code, error.message, error.details, as_json=args.as_json)
    except OSError:
        return _fail(
            ErrorCode.IMPORT_FILE_INVALID,
            "Не удалось прочитать файл",
            {},
            as_json=args.as_json,
        )
    except Exception as error:  # pragma: no cover - defensive CLI boundary
        return _fail(
            ErrorCode.INTERNAL_ERROR,
            "Не удалось обработать отчёт",
            {"error_type": type(error).__name__},
            as_json=args.as_json,
        )


def _read_report(path: Path) -> bytes:
    """Read and size-check the report, mirroring the API upload limits."""

    if path.suffix.lower() != XLSX_SUFFIX:
        raise AppError(
            ErrorCode.IMPORT_FILE_INVALID,
            "Поддерживаются только файлы .xlsx",
            status_code=400,
            details={"filename": path.name},
        )

    try:
        size = path.stat().st_size
        if size > MAX_UPLOAD_BYTES:
            raise AppError(
                ErrorCode.IMPORT_FILE_TOO_LARGE,
                "Файл отчёта больше 20 МБ",
                status_code=413,
                details={"max_bytes": MAX_UPLOAD_BYTES, "size_bytes": size},
            )
        data = path.read_bytes()
    except AppError:
        raise
    except OSError as error:
        reason = error.strerror or "ошибка чтения"
        raise AppError(
            ErrorCode.IMPORT_FILE_INVALID,
            f"Не удалось прочитать файл {path.name}: {reason}",
            status_code=400,
        ) from error

    validate_xlsx_bytes(data)
    return data


def _load_asset_map(raw: str | None) -> dict[str, int]:
    """Parse an inline JSON object or a JSON file with ``{"CODE": 123}``."""

    if raw is None or not raw.strip():
        return {}

    text = raw
    if not raw.lstrip().startswith("{"):
        candidate = Path(raw)
        if candidate.is_file():
            try:
                with candidate.open(encoding="utf-8") as stream:
                    text = stream.read(MAX_ASSET_MAP_CHARS + 1)
            except OSError as error:
                reason = error.strerror or "ошибка чтения"
                raise AppError(
                    ErrorCode.IMPORT_ASSET_MAP_INVALID,
                    f"Не удалось прочитать asset_map {candidate.name}: {reason}",
                    status_code=400,
                ) from error
        else:
            text = raw
    return parse_asset_map(text)


def _check_expected_sha256(expected: str | None, actual: str) -> None:
    """Reject a file replaced between preview and commit."""

    if not expected:
        return
    normalized = expected.strip().lower()
    if normalized != actual:
        raise AppError(
            ErrorCode.IMPORT_CONFLICT,
            "Файл отчёта изменился после предпросмотра: импорт отменён",
            status_code=409,
            details={"expected_sha256": normalized, "actual_sha256": actual},
        )


def _preview(
    report: ParsedReport,
    asset_map: dict[str, int],
    sha256: str,
    *,
    as_json: bool,
) -> int:
    """Build a read-only preview and return 0 only when it can be committed."""

    with SessionLocal() as session:
        mapping = validate_asset_map_ids(session, asset_map)
        preview = build_preview(session, report, asset_map=mapping)

    out = BrokerImportPreviewOut.from_preview(preview, sha256=sha256)
    if as_json:
        _print_json({"ok": True, "preview": out.model_dump(mode="json")})
    else:
        _print_preview(out)

    ready = out.can_commit and (out.counts.deals_importable > 0 or out.counts.adjustments_total > 0)
    return EXIT_OK if ready else EXIT_NOT_READY


def _commit(report: ParsedReport, asset_map: dict[str, int], args: argparse.Namespace) -> int:
    """Run the transactional import with a configured MOEX client."""

    client = MoexClient.from_settings(get_settings())
    try:
        with SessionLocal() as session:
            result = commit_import(
                session,
                report,
                client=client,
                asset_map=asset_map,
                allow_skips=args.allow_skips,
                accept_mismatches=args.accept_mismatches,
            )
    finally:
        client.close()

    out = BrokerImportCommitOut.from_result(result)
    if args.as_json:
        _print_json({"ok": True, "result": out.model_dump(mode="json")})
    else:
        _print_commit(out)
    return EXIT_OK


def _print_json(payload: dict[str, Any]) -> None:
    print(json.dumps(payload, ensure_ascii=False, indent=2, default=str))


def _print_preview(out: BrokerImportPreviewOut) -> None:
    period = out.period
    print(f"Отчёт: {out.broker} ({out.broker_key})")
    print(
        f"Период: {period.date_from.strftime('%d.%m.%Y')} — {period.date_to.strftime('%d.%m.%Y')}"
    )
    print(f"SHA-256: {out.sha256}")
    print(
        "Сделки: "
        f"{out.counts.deals_total} (к импорту {out.counts.deals_importable}, "
        f"дубли {out.counts.deals_duplicate}, пропуски {out.counts.deals_skipped}, "
        f"ошибки {out.counts.deals_error})"
    )
    print(f"Активы: {out.counts.assets_total}")
    print(
        "Корректировки: "
        f"{out.counts.adjustments_total} "
        f"(IN {out.counts.adjustments_in}, OUT {out.counts.adjustments_out}, "
        f"уже применены {out.counts.adjustments_duplicate}, "
        f"ошибки {out.counts.adjustments_error})"
    )
    print(
        "Цепочка: "
        f"{'сходится' if out.chain_ok else 'не сходится'}; "
        f"требуется подтверждение: {'да' if out.requires_confirmation else 'нет'}"
    )
    print(f"Можно импортировать: {'да' if out.can_commit else 'нет'}")
    _print_issues(out)

    if not out.can_commit:
        print(
            "Предпросмотр не готов к импорту: устраните ошибки или повторите с --accept-mismatches."
        )
    elif out.counts.deals_importable == 0:
        print("В отчёте нет новых сделок для импорта.")


def _print_commit(out: BrokerImportCommitOut) -> None:
    print("Импорт завершён:")
    print(f"  импортировано сделок: {out.imported_deals}")
    print(f"  пропущено: {out.skipped_deals}")
    print(f"  дублей: {out.duplicate_deals}")
    print(f"  создано корректировок: {out.adjustments_created}")
    print(f"  пропущено корректировок: {out.adjustments_skipped}")
    print(f"  создано активов: {out.created_assets}")
    print(f"  сохранено алиасов: {out.aliases_saved}")
    first_trade = out.first_trade_date.strftime("%d.%m.%Y") if out.first_trade_date else "—"
    print(f"  первая сделка: {first_trade}")
    print(f"  обновить котировки: {'да' if out.quotes_refresh_required else 'нет'}")
    if out.warnings:
        print("Предупреждения:")
        for warning in out.warnings:
            print(f"  - {warning}")


def _print_issues(out: BrokerImportPreviewOut) -> None:
    if not out.issues:
        return
    print(
        f"Проблемы ({out.counts.issues_error} ошибок, {out.counts.issues_warning} предупреждений):"
    )
    for issue in out.issues:
        row = f", строка {issue.row_number}" if issue.row_number is not None else ""
        print(f"  [{issue.severity}] {issue.code}{row}: {issue.message}")


def _fail(code: object, message: str, details: dict[str, Any], *, as_json: bool) -> int:
    """Print a safe error and return the error exit code."""

    if as_json:
        payload = {
            "ok": False,
            "error": {
                "code": str(code),
                "message": message,
                "details": details,
            },
        }
        print(json.dumps(payload, ensure_ascii=False, default=str), file=sys.stderr)
    else:
        print(f"Ошибка: {message} ({code})", file=sys.stderr)
    return EXIT_ERROR


if __name__ == "__main__":
    raise SystemExit(main())
