"""Commit service for the broker import (plan §7, §8).

The commit reuses the read-only :func:`build_preview` decision table and then
writes everything in one transaction: resolved assets, broker aliases and
``BROKER`` operations. Nothing in this module commits before the whole import
is validated; asset helpers are called with ``commit=False`` so the caller owns
the outer transaction here.

After the import transaction succeeds, cached snapshots from the first imported
trade date are invalidated and today's snapshot is recomputed. A snapshot
failure is logged but never rolls the import back, mirroring the daily job.
"""

import logging
from collections.abc import Mapping
from datetime import date, time

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.enums import AssetType, OperationSource, OperationType, PriceType
from app.core.errors import AppError, ErrorCode
from app.db.models.asset import Asset
from app.db.models.broker_alias import BrokerAssetAlias
from app.db.models.operation import Operation
from app.providers.broker import ParsedDeal, ParsedIssue, ParsedReport
from app.providers.moex.client import MoexClient
from app.providers.moex.errors import MoexNotFound
from app.services import (
    asset_service,
    bondization_service,
    operation_service,
    portfolio_service,
    position_service,
    snapshot_service,
)
from app.services.broker_import_asset_map import validate_asset_map_ids
from app.services.broker_import_models import (
    AdjustmentDirection,
    AdjustmentStatus,
    AssetResolution,
    BrokerAdjustmentPreview,
    BrokerChainRow,
    BrokerDealPreview,
    BrokerImportPreview,
    BrokerImportResult,
    ChainStatus,
    DealStatus,
    adjustment_external_id,
    alias_code,
)
from app.services.broker_import_preview import build_preview
from app.services.broker_import_resolver import is_supported_board

__all__ = ["commit_import"]

logger = logging.getLogger(__name__)

_NOTE_LIMIT = 500
_EXTERNAL_ID_LIMIT = 128
_BLOCKING_CHAIN_STATUSES = frozenset(
    (
        ChainStatus.MISSING_IN_DB,
        ChainStatus.MISMATCH,
        ChainStatus.EXTRA_IN_DB,
        ChainStatus.OVERSOLD,
    )
)
_CONFIRMATION_CHAIN_STATUSES = frozenset((ChainStatus.CORPORATE_ACTION, ChainStatus.UNSUPPORTED))


def commit_import(
    session: Session,
    report: ParsedReport,
    *,
    client: MoexClient | None,
    asset_map: Mapping[str, int] | None = None,
    allow_skips: bool = False,
    accept_mismatches: bool = False,
) -> BrokerImportResult:
    """Import ``report`` in a single transaction and return a summary.

    ``asset_map`` maps a report code to a local asset id and wins over aliases
    and local lookup, which is how a manually mapped ``UNRESOLVED`` code is
    imported. ``allow_skips`` drops deal-level errors; ``accept_mismatches``
    acknowledges chain discrepancies and corporate actions. ``OVERSOLD`` is
    never accepted without skipping the offending sale.
    """

    normalized_map = _validate_asset_map(session, asset_map)
    preview = build_preview(session, report, asset_map=normalized_map)
    _raise_deal_errors(preview, allow_skips=allow_skips)

    importable = [deal for deal in preview.deals if deal.status is DealStatus.IMPORT]
    duplicate_deals = sum(1 for deal in preview.deals if deal.status is DealStatus.DUPLICATE)
    planned_adjustments = [
        item for item in preview.adjustments if item.status is AdjustmentStatus.PLANNED
    ]
    parser_errors = _parser_errors(report)
    skipped_errors = (
        sum(1 for deal in preview.deals if deal.status is DealStatus.ERROR) if allow_skips else 0
    )
    skipped_parser_errors = len(parser_errors) if allow_skips else 0
    skipped_deals = preview.counts.deals_skipped + skipped_errors + skipped_parser_errors
    warnings = _warnings(preview, allow_skips=allow_skips)
    if allow_skips:
        warnings.extend(
            f"Строка {issue.row_number} пропущена: {issue.message}" for issue in parser_errors
        )

    # A fully imported report is a successful no-op even when its chain still
    # needs confirmation: there is nothing left to write.
    if not importable and not planned_adjustments:
        already_applied = any(
            item.status is AdjustmentStatus.ALREADY_APPLIED for item in preview.adjustments
        )
        if duplicate_deals or already_applied:
            return _result(
                preview,
                imported_deals=0,
                skipped_deals=skipped_deals,
                duplicate_deals=duplicate_deals,
                adjustments_created=0,
                adjustments_skipped=sum(
                    1
                    for item in preview.adjustments
                    if item.status
                    not in (AdjustmentStatus.PLANNED, AdjustmentStatus.ALREADY_APPLIED)
                ),
                created_assets=0,
                aliases_saved=0,
                first_trade_date=None,
                warnings=warnings,
                quotes_refresh_required=False,
            )
        if preview.adjustments:
            if allow_skips:
                skipped_adjustments = sum(
                    1
                    for item in preview.adjustments
                    if item.status
                    not in (AdjustmentStatus.PLANNED, AdjustmentStatus.ALREADY_APPLIED)
                )
                warnings.extend(_skipped_adjustment_warnings(preview))
                return _result(
                    preview,
                    imported_deals=0,
                    skipped_deals=skipped_deals,
                    duplicate_deals=duplicate_deals,
                    adjustments_created=0,
                    adjustments_skipped=skipped_adjustments,
                    created_assets=0,
                    aliases_saved=0,
                    first_trade_date=None,
                    warnings=warnings,
                    quotes_refresh_required=False,
                )
            _raise_adjustment_blocks(preview, allow_skips=False)
        _raise_parser_errors(parser_errors, allow_skips=allow_skips)
        raise AppError(
            ErrorCode.IMPORT_NO_DEALS,
            "В отчёте нет сделок, доступных для импорта",
            status_code=400,
            details={
                "deals_total": preview.counts.deals_total,
                "deals_skipped": preview.counts.deals_skipped,
                "deals_error": preview.counts.deals_error,
            },
        )

    # A broken 1.1 row never becomes a deal, so its error only exists in
    # ``report.issues``/``preview.counts.issues_error``. It must still block a
    # strict import; with skips it is counted and reported as a warning.
    _raise_parser_errors(parser_errors, allow_skips=allow_skips)
    defer_chain_gate = _has_unknown_final_assets(report, importable)
    if not defer_chain_gate:
        _raise_chain_blocks(
            preview,
            allow_skips=allow_skips,
            accept_mismatches=accept_mismatches,
        )

    parsed_by_row_number = {deal.row_number: deal for deal in report.deals}

    try:
        assets_by_key, created_assets, skipped_assets = _resolve_assets(
            session,
            report,
            importable,
            client=client,
            allow_skips=allow_skips,
        )
        if defer_chain_gate:
            _raise_chain_blocks(
                preview,
                allow_skips=allow_skips,
                accept_mismatches=accept_mismatches,
                ignored_codes={code for code, _ in skipped_assets},
            )
        _raise_adjustment_blocks(preview, allow_skips=allow_skips)
        operations, late_duplicates, skipped_missing_assets = _build_operations(
            session,
            importable,
            parsed_by_row_number,
            assets_by_key,
        )
        duplicate_deals += late_duplicates
        skipped_deals += skipped_missing_assets
        warnings.extend(skipped_assets.values())
        (
            adjustment_operations,
            adjustment_created,
            adjustment_skipped,
            adjustment_warnings,
        ) = _build_adjustment_operations(
            session,
            report,
            preview,
            client=client,
            allow_skips=allow_skips,
        )
        operations.extend(adjustment_operations)
        created_assets += adjustment_created
        warnings.extend(adjustment_warnings)
        if operations:
            session.add_all(operations)
            session.flush()
            for asset_id in sorted({operation.asset_id for operation in operations}):
                try:
                    position_service.validate_operation_sequence(session, asset_id)
                except AppError as error:
                    logger.warning(
                        "Broker import history validation failed for asset %s: %s",
                        asset_id,
                        error.code,
                    )
                    raise AppError(
                        ErrorCode.IMPORT_CONFLICT,
                        "История операций актива стала некорректной: импорт отменён",
                        status_code=409,
                        details={
                            "asset_id": asset_id,
                            "reason": error.code,
                            **{
                                key: error.details[key]
                                for key in ("available", "requested", "trade_date")
                                if key in error.details
                            },
                        },
                    ) from error
        aliases_saved = _save_aliases(
            session,
            preview.broker_key,
            importable,
            assets_by_key,
        )
        session.flush()
        first_trade_date = min(
            (operation.trade_date for operation in operations),
            default=None,
        )
        session.commit()
    except AppError:
        session.rollback()
        raise
    except Exception as error:
        session.rollback()
        logger.exception("Broker import failed and was rolled back")
        raise AppError(
            ErrorCode.IMPORT_CONFLICT,
            "Не удалось импортировать отчёт: конфликт данных",
            status_code=409,
            details={"error_type": type(error).__name__},
        ) from error

    _refresh_snapshots(session, first_trade_date)

    return _result(
        preview,
        imported_deals=len(operations) - len(adjustment_operations),
        skipped_deals=skipped_deals,
        duplicate_deals=duplicate_deals,
        adjustments_created=len(adjustment_operations),
        adjustments_skipped=adjustment_skipped,
        created_assets=created_assets,
        aliases_saved=aliases_saved,
        first_trade_date=first_trade_date,
        warnings=warnings,
        quotes_refresh_required=bool(operations),
    )


# --------------------------------------------------------------------- checks


def _validate_asset_map(session: Session, asset_map: Mapping[str, int] | None) -> dict[str, int]:
    """Normalize keys, bound ids and reject assets that no longer exist."""

    return validate_asset_map_ids(session, asset_map)


def _parser_errors(report: ParsedReport) -> list[ParsedIssue]:
    """Return parser-level errors that did not become a ``ParsedDeal``."""

    return [issue for issue in report.issues if issue.severity == "error"]


def _raise_parser_errors(errors: list[ParsedIssue], *, allow_skips: bool) -> None:
    if not errors or allow_skips:
        return
    raise AppError(
        ErrorCode.IMPORT_HAS_ERRORS,
        f"В отчёте {len(errors)} строк с ошибками разбора: импорт отменён",
        status_code=400,
        details={
            "errors": [
                {
                    "section": str(issue.section),
                    "row_number": issue.row_number,
                    "code": str(issue.code),
                    "message": issue.message,
                }
                for issue in errors
            ]
        },
    )


def _raise_deal_errors(preview: BrokerImportPreview, *, allow_skips: bool) -> None:
    errors = [deal for deal in preview.deals if deal.status is DealStatus.ERROR]
    if not errors or allow_skips:
        return
    raise AppError(
        ErrorCode.IMPORT_HAS_ERRORS,
        f"В отчёте {len(errors)} проблемных сделок: импорт отменён",
        status_code=400,
        details={
            "errors": [
                {
                    "row": deal.row_number,
                    "trade_number": deal.trade_number,
                    "code": deal.code,
                    "reason": deal.reason,
                }
                for deal in errors
            ]
        },
    )


def _raise_chain_blocks(
    preview: BrokerImportPreview,
    *,
    allow_skips: bool,
    accept_mismatches: bool,
    ignored_codes: set[str] | None = None,
) -> None:
    ignored = {code.strip().upper() for code in (ignored_codes or set())}
    blocking = [
        row
        for row in preview.chain
        if row.status in _BLOCKING_CHAIN_STATUSES and row.code.strip().upper() not in ignored
    ]
    oversold = [row for row in blocking if row.status is ChainStatus.OVERSOLD]
    # Checked first so an acknowledged discrepancy still cannot swallow an
    # oversell: the offending sale must be skipped explicitly.
    if oversold and not (allow_skips and accept_mismatches):
        if not allow_skips:
            message = "Продажа уводит позицию в минус: разрешите пропуск проблемных сделок"
        else:
            message = "Продажа уводит позицию в минус: подтвердите расхождения цепочки"
        raise AppError(
            ErrorCode.IMPORT_CHAIN_MISMATCH,
            message,
            status_code=409,
            details={"chain": [_chain_details(row) for row in oversold]},
        )
    if blocking and not accept_mismatches:
        raise AppError(
            ErrorCode.IMPORT_CHAIN_MISMATCH,
            "Остатки не сходятся с базой: импорт отменён",
            status_code=409,
            details={"chain": [_chain_details(row) for row in blocking]},
        )

    confirmation = [
        row
        for row in preview.chain
        if row.status in _CONFIRMATION_CHAIN_STATUSES and row.code.strip().upper() not in ignored
    ]
    if confirmation and not accept_mismatches:
        raise AppError(
            ErrorCode.IMPORT_CHAIN_MISMATCH,
            "Импорт требует подтверждения расхождений цепочки",
            status_code=409,
            details={"chain": [_chain_details(row) for row in confirmation]},
        )


def _raise_adjustment_blocks(preview: BrokerImportPreview, *, allow_skips: bool) -> None:
    blocked = [
        item
        for item in preview.adjustments
        if item.status in (AdjustmentStatus.ERROR, AdjustmentStatus.UNRESOLVED)
    ]
    if not blocked or allow_skips:
        return
    raise AppError(
        ErrorCode.IMPORT_HAS_ERRORS,
        f"Корректировки по 3.1 не готовы: {len(blocked)}",
        status_code=400,
        details={
            "adjustments": [
                {
                    "code": item.code,
                    "isin": item.isin,
                    "direction": item.direction.value,
                    "quantity": item.quantity,
                    "status": item.status.value,
                    "reason": item.reason,
                }
                for item in blocked
            ]
        },
    )


def _chain_details(row: BrokerChainRow) -> dict[str, object]:
    return {
        "isin": row.isin,
        "code": row.code,
        "status": row.status.value,
        "reason": row.reason,
        "opening_db": row.opening_db,
        "opening_report": row.opening_report,
        "computed_closing": row.computed_closing,
        "report_closing": row.report_closing,
    }


# --------------------------------------------------------------------- assets


def _resolve_assets(
    session: Session,
    report: ParsedReport,
    importable: list[BrokerDealPreview],
    *,
    client: MoexClient | None,
    allow_skips: bool,
) -> tuple[dict[tuple[str, str], int], int, dict[tuple[str, str], str]]:
    """Resolve every ``(code, board)`` of importable deals once.

    A MOEX failure while creating a ``WILL_CREATE`` asset is fatal by default.
    With ``allow_skips`` the affected keys are returned as skipped instead, so
    one unavailable security does not discard the rest of the report.
    """

    assets_by_key: dict[tuple[str, str], int] = {}
    skipped: dict[tuple[str, str], str] = {}
    created = 0
    created_ids: set[int] = set()
    refreshed_bonds: set[int] = set()
    failed_bond_assets: set[int] = set()

    for deal in importable:
        code = str(deal.code).strip().upper()
        board = (deal.board or "").strip().upper()
        key = (code, board)
        if key in assets_by_key or key in skipped:
            continue

        asset = _lookup_asset(session, deal.asset_id)
        if asset is None and deal.asset_resolution not in (
            AssetResolution.UNRESOLVED,
            AssetResolution.EXISTING,
            AssetResolution.ALIAS,
        ):
            asset = _find_local(session, code, deal.isin)
        if asset is None:
            if deal.asset_resolution in (
                AssetResolution.UNRESOLVED,
                AssetResolution.EXISTING,
                AssetResolution.ALIAS,
            ):
                if allow_skips:
                    skipped[key] = f"Актив {code} ({board}) не сопоставлен: сделки пропущены"
                    continue
                raise AppError(
                    ErrorCode.IMPORT_ASSET_UNRESOLVED,
                    f"Не удалось сопоставить код {deal.code} с активом",
                    status_code=400,
                    details={
                        "row": deal.row_number,
                        "code": deal.code,
                        "isin": deal.isin,
                        "board": deal.board,
                    },
                )
            if client is None:
                if allow_skips:
                    skipped[key] = f"Актив {code} ({board}) не создан: сделки пропущены"
                    continue
                raise AppError(
                    ErrorCode.IMPORT_MOEX_REQUIRED,
                    f"Для создания актива {code} нужен клиент MOEX",
                    status_code=502,
                    details={"code": code, "board": board},
                )
            try:
                create_board = board
                if not is_supported_board(create_board):
                    info = client.get_security_info(code)
                    create_board = info.board.strip().upper()
                    if not is_supported_board(create_board):
                        raise AppError(
                            ErrorCode.IMPORT_ASSET_UNRESOLVED,
                            f"MOEX вернул неподдерживаемую площадку для {code}",
                            status_code=502,
                            details={"code": code, "board": info.board},
                        )
                asset = asset_service.create_from_moex(
                    session,
                    client,
                    secid=code,
                    board=create_board,
                    commit=False,
                    sync_coupons=False,
                )
            except Exception as error:
                logger.exception("MOEX asset creation failed for %s (%s)", code, board)
                final_quantity = _final_quantity(report, code, deal.isin)
                if isinstance(error, MoexNotFound) and final_quantity == 0:
                    skipped[key] = (
                        f"Актив {code} не найден на MOEX и закрыт (остаток 0): "
                        "сделки пропущены [DELISTED_OR_FOREIGN_CLOSED]"
                    )
                    continue
                if allow_skips:
                    skipped[key] = f"Актив {code} ({board}) не создан: сделки пропущены"
                    continue
                raise AppError(
                    ErrorCode.IMPORT_ASSET_UNRESOLVED,
                    f"MOEX недоступен для кода {code} ({board})",
                    status_code=502,
                    details={
                        "code": code,
                        "board": board,
                        "error_type": type(error).__name__,
                    },
                ) from error
            created += 1
            created_ids.add(asset.id)
        elif asset.id in failed_bond_assets:
            skipped[key] = f"График {code} ({board}) недоступен: сделки пропущены"
        elif (
            asset.type is AssetType.BOND
            and asset.id not in created_ids
            and asset.id not in refreshed_bonds
        ):
            refreshed_bonds.add(asset.id)
            try:
                _ensure_bondization(session, asset, client)
            except AppError:
                if allow_skips:
                    failed_bond_assets.add(asset.id)
                    skipped[key] = f"График {code} ({board}) недоступен: сделки пропущены"
                    continue
                raise

        if key not in skipped:
            assets_by_key[key] = asset.id

    return assets_by_key, created, skipped


def _lookup_asset(session: Session, asset_id: int | None) -> Asset | None:
    if asset_id is None:
        return None
    return session.get(Asset, asset_id)


def _final_quantity(report: ParsedReport, code: str, isin: str | None) -> int | None:
    """Return the report's final quantity for a code/ISIN, or ``None``."""

    normalized_code = code.strip().upper()
    normalized_isin = (isin or "").strip().upper()
    total = 0
    found = False
    for balance in report.balances:
        balance_code = balance.code.strip().upper()
        balance_isin = (balance.isin or "").strip().upper()
        if balance_code == normalized_code or (normalized_isin and balance_isin == normalized_isin):
            found = True
            total += balance.outgoing
    return total if found else None


def _has_unknown_final_assets(
    report: ParsedReport,
    importable: list[BrokerDealPreview],
) -> bool:
    """True when a new asset has no 3.1 row and A2 must inspect MOEX first."""

    return any(
        deal.asset_id is None
        and deal.asset_resolution is AssetResolution.WILL_CREATE
        and _final_quantity(report, deal.code, deal.isin) is None
        for deal in importable
    )


def _find_local(session: Session, code: str, isin: str | None) -> Asset | None:
    """Case-insensitive local lookup by secid, then by ISIN."""

    asset = session.scalar(
        select(Asset).where(func.upper(Asset.secid) == code).order_by(Asset.id).limit(1)
    )
    if asset is not None or not isin:
        return asset
    return session.scalar(
        select(Asset)
        .where(func.upper(Asset.isin) == isin.strip().upper())
        .order_by(Asset.id)
        .limit(1)
    )


def _ensure_bondization(session: Session, asset: Asset, client: MoexClient | None) -> None:
    """Refresh the schedule of a pre-existing bond once per commit.

    Loading only missing schedules is not enough: an amortization declared
    after the first download would silently leave the full face value in
    ``current_face_value_kopecks`` and skew percent prices. Only amortizations
    are synced: the broker import must not create or update expected coupons in
    ``income``. Without a client the import still proceeds: the frozen
    ``initial_face_value_kopecks`` is enough to normalize percent prices.
    """

    if client is None:
        return
    try:
        bondization = client.get_bondization(asset.secid)
        portfolio_id = portfolio_service.ensure_default_portfolio(session, commit=False).id
        bondization_service.sync_bondization(
            session,
            asset,
            bondization,
            portfolio_id=portfolio_id,
            include_coupons=False,
        )
    except Exception as error:
        logger.exception("Bondization refresh failed for %s", asset.secid)
        raise AppError(
            ErrorCode.IMPORT_ASSET_UNRESOLVED,
            f"MOEX недоступен для графика облигации {asset.secid}",
            status_code=502,
            details={
                "asset_id": asset.id,
                "secid": asset.secid,
                "error_type": type(error).__name__,
            },
        ) from error


# ----------------------------------------------------------------- operations


def _build_operations(
    session: Session,
    importable: list[BrokerDealPreview],
    parsed_by_row_number: dict[int, ParsedDeal],
    assets_by_key: dict[tuple[str, str], int],
) -> tuple[list[Operation], int, int]:
    portfolio_id = portfolio_service.ensure_default_portfolio(session, commit=False).id
    ordered = sorted(
        importable,
        key=lambda deal: (
            deal.trade_date,
            deal.trade_time or time.min,
            deal.row_number,
        ),
    )
    planned: list[tuple[ParsedDeal, Operation]] = []
    external_ids: list[str] = []
    skipped_missing_assets = 0
    for preview_deal in ordered:
        parsed = parsed_by_row_number.get(preview_deal.row_number)
        if parsed is None or parsed.trade_number != preview_deal.trade_number:
            raise AppError(
                ErrorCode.IMPORT_CONFLICT,
                "Сделка не совпала со строкой отчёта: импорт отменён",
                status_code=409,
                details={"row": preview_deal.row_number, "code": preview_deal.code},
            )
        key = (
            str(preview_deal.code).strip().upper(),
            (preview_deal.board or "").strip().upper(),
        )
        asset_id = assets_by_key.get(key)
        if asset_id is None:
            skipped_missing_assets += 1
            continue
        asset = session.get(Asset, asset_id)
        if asset is None:
            raise AppError(
                ErrorCode.IMPORT_ASSET_UNRESOLVED,
                f"Актив {asset_id} исчез во время импорта",
                status_code=400,
                details={"asset_id": asset_id},
            )
        normalized = operation_service.normalize_price(
            session,
            asset,
            parsed.trade_date,
            parsed.price,
            parsed.price_currency,
        )
        operation = Operation(
            portfolio_id=portfolio_id,
            asset_id=asset_id,
            type=parsed.side,
            trade_date=parsed.trade_date,
            quantity=parsed.quantity,
            price_micro=normalized.price_micro,
            input_price_micro=normalized.input_price_micro,
            input_price_type=normalized.input_price_type,
            face_value_kopecks=normalized.face_value_kopecks,
            note=_operation_note(parsed),
            external_id=preview_deal.external_id,
            source=OperationSource.BROKER,
        )
        planned.append((parsed, operation))
        external_ids.append(preview_deal.external_id)

    existing = set()
    if external_ids:
        existing = {
            external_id
            for external_id in session.scalars(
                select(Operation.external_id).where(Operation.external_id.in_(external_ids))
            )
            if external_id is not None
        }
    operations = [operation for _, operation in planned if operation.external_id not in existing]
    return operations, len(planned) - len(operations), skipped_missing_assets


def _build_adjustment_operations(
    session: Session,
    report: ParsedReport,
    preview: BrokerImportPreview,
    *,
    client: MoexClient | None,
    allow_skips: bool,
) -> tuple[list[Operation], int, int, list[str]]:
    portfolio_id = portfolio_service.ensure_default_portfolio(session, commit=False).id
    operations: list[Operation] = []
    warnings: list[str] = []
    created = 0
    skipped = 0
    cache: dict[tuple[str, str], int] = {}

    for item in preview.adjustments:
        if item.status is AdjustmentStatus.ALREADY_APPLIED:
            continue
        if item.status is not AdjustmentStatus.PLANNED:
            skipped += 1
            warnings.append(
                f"Корректировка {item.code} ({item.direction.value}) пропущена: {item.status.value}"
            )
            continue
        key = (item.code.strip().upper(), (item.isin or "").strip().upper())
        asset_id = cache.get(key)
        if asset_id is None:
            asset_id, created_delta, warning = _resolve_adjustment_asset(
                session,
                item,
                client=client,
                allow_skips=allow_skips,
            )
            created += created_delta
            if warning is not None:
                warnings.append(warning)
                skipped += 1
                continue
            if asset_id is None:
                skipped += 1
                continue
            cache[key] = asset_id

        asset = session.get(Asset, asset_id)
        if asset is None:
            raise AppError(
                ErrorCode.IMPORT_ASSET_UNRESOLVED,
                f"Актив {asset_id} исчез во время импорта корректировки",
                status_code=400,
                details={"asset_id": asset_id},
            )
        external_id = adjustment_external_id(
            preview.broker_key,
            report.period_to,
            item.isin,
            item.code,
            item.direction,
        )
        exists = session.scalar(
            select(Operation.id).where(Operation.external_id == external_id).limit(1)
        )
        if exists is not None:
            continue
        face_value = (
            bondization_service.current_face_value_kopecks(session, asset, report.period_to)
            if asset.type is AssetType.BOND
            else None
        )
        operation = Operation(
            portfolio_id=portfolio_id,
            asset_id=asset_id,
            type=(
                OperationType.ADJUST_IN
                if item.direction is AdjustmentDirection.IN
                else OperationType.ADJUST_OUT
            ),
            trade_date=(
                report.period_from if item.direction is AdjustmentDirection.IN else report.period_to
            ),
            quantity=item.quantity,
            price_micro=1,
            input_price_micro=1,
            input_price_type=PriceType.RUB,
            face_value_kopecks=face_value,
            note=_adjustment_note(report, item),
            external_id=external_id,
            source=OperationSource.BROKER,
        )
        operations.append(operation)

    return operations, created, skipped, warnings


def _resolve_adjustment_asset(
    session: Session,
    item: BrokerAdjustmentPreview,
    *,
    client: MoexClient | None,
    allow_skips: bool,
) -> tuple[int | None, int, str | None]:
    asset = session.get(Asset, item.asset_id) if item.asset_id is not None else None
    if asset is None:
        asset = _find_local(session, item.code.strip().upper(), item.isin)
    if asset is not None:
        return asset.id, 0, None

    if client is None:
        if allow_skips:
            return None, 0, f"Корректировка {item.code}: актив не создан, пропущена"
        raise AppError(
            ErrorCode.IMPORT_MOEX_REQUIRED,
            f"Для создания актива {item.code} нужен клиент MOEX",
            status_code=502,
            details={"code": item.code, "board": None},
        )
    try:
        info = client.get_security_info(item.code)
        if not is_supported_board(info.board):
            if allow_skips:
                return None, 0, f"Корректировка {item.code}: площадка MOEX не поддерживается"
            raise AppError(
                ErrorCode.IMPORT_ASSET_UNRESOLVED,
                f"MOEX вернул неподдерживаемую площадку для {item.code}",
                status_code=502,
                details={"code": item.code, "board": info.board},
            )
        asset = asset_service.create_from_moex(
            session,
            client,
            secid=item.code,
            board=info.board,
            commit=False,
            sync_coupons=False,
        )
    except AppError:
        if allow_skips:
            return None, 0, f"Корректировка {item.code}: актив не создан, пропущена"
        raise
    except Exception as error:
        logger.exception("MOEX adjustment asset creation failed for %s", item.code)
        if allow_skips:
            return None, 0, f"Корректировка {item.code}: MOEX недоступен, пропущена"
        raise AppError(
            ErrorCode.IMPORT_ASSET_UNRESOLVED,
            f"MOEX недоступен для кода {item.code}",
            status_code=502,
            details={"code": item.code, "error_type": type(error).__name__},
        ) from error
    return asset.id, 1, None


def _adjustment_note(report: ParsedReport, item: BrokerAdjustmentPreview) -> str:
    text = (
        f"Корректировка по 3.1 за {report.period_from.isoformat()}–"
        f"{report.period_to.isoformat()}: {item.reason}"
    )
    return text[:_NOTE_LIMIT]


def _operation_note(deal: ParsedDeal) -> str | None:
    note = deal.note
    if not is_supported_board(deal.board):
        venue = deal.board or deal.venue or "—"
        prefix = f"Площадка {venue}; "
        note = f"{prefix}{note}" if note else prefix.rstrip()
    if not note:
        return None
    return note[:_NOTE_LIMIT]


# -------------------------------------------------------------------- aliases


def _save_aliases(
    session: Session,
    broker: str,
    importable: list[BrokerDealPreview],
    assets_by_key: dict[tuple[str, str], int],
) -> int:
    targets: dict[str, int] = {}
    for deal in importable:
        code = alias_code(str(deal.code))
        if not code:
            continue
        asset_id = assets_by_key.get(
            (str(deal.code).strip().upper(), (deal.board or "").strip().upper())
        )
        if asset_id is None:
            continue
        targets[code] = asset_id
    if not targets:
        return 0

    existing = {
        alias_code(alias.code): alias
        for alias in session.scalars(
            select(BrokerAssetAlias).where(
                BrokerAssetAlias.broker == broker,
                BrokerAssetAlias.code.in_(sorted(targets)),
            )
        )
    }
    saved = 0
    for code, asset_id in sorted(targets.items()):
        alias = existing.get(code)
        if alias is None:
            session.add(BrokerAssetAlias(broker=broker, code=code, asset_id=asset_id))
            saved += 1
        elif alias.asset_id != asset_id:
            # A manual mapping wins over a previously stored alias.
            alias.asset_id = asset_id
            saved += 1
    session.flush()
    return saved


# ------------------------------------------------------------------ snapshots


def _refresh_snapshots(session: Session, first_trade_date: date | None) -> None:
    if first_trade_date is None:
        return
    portfolio = portfolio_service.get_portfolio(session)
    try:
        snapshot_service.invalidate_from(
            session,
            first_trade_date,
            portfolio_id=portfolio.id if portfolio is not None else None,
        )
        snapshot_service.compute_and_store(session)
        session.commit()
    except Exception:
        session.rollback()
        logger.exception("Failed to refresh portfolio snapshots after broker import")


# --------------------------------------------------------------------- result


def _skipped_adjustment_warnings(preview: BrokerImportPreview) -> list[str]:
    return [
        f"Корректировка {item.code} ({item.direction.value}) пропущена: {item.status.value}"
        for item in preview.adjustments
        if item.status not in (AdjustmentStatus.PLANNED, AdjustmentStatus.ALREADY_APPLIED)
    ]


def _warnings(preview: BrokerImportPreview, *, allow_skips: bool) -> list[str]:
    warnings = [issue.message for issue in preview.issues if issue.severity == "warning"]
    if allow_skips:
        warnings.extend(
            f"Сделка {deal.trade_number} пропущена: {deal.reason}"
            for deal in preview.deals
            if deal.status is DealStatus.ERROR
        )
    return warnings


def _result(
    preview: BrokerImportPreview,
    *,
    imported_deals: int,
    skipped_deals: int,
    duplicate_deals: int,
    adjustments_created: int,
    adjustments_skipped: int,
    created_assets: int,
    aliases_saved: int,
    first_trade_date: date | None,
    warnings: list[str],
    quotes_refresh_required: bool,
) -> BrokerImportResult:
    return BrokerImportResult(
        imported_deals=imported_deals,
        skipped_deals=skipped_deals,
        duplicate_deals=duplicate_deals,
        adjustments_created=adjustments_created,
        adjustments_skipped=adjustments_skipped,
        created_assets=created_assets,
        aliases_saved=aliases_saved,
        first_trade_date=first_trade_date,
        quotes_refresh_required=quotes_refresh_required,
        warnings=warnings,
        chain_ok=preview.chain_ok,
        requires_confirmation=preview.requires_confirmation,
    )
