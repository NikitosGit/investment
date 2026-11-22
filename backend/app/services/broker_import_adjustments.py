"""Section 3.1 adjustment planning for the broker import (Phase 6b).

The reconciler compares the report's opening balance with the database and the
report's deals with the closing balance. Anything left (corporate actions,
transfers, splits, repo settlement) becomes a quantity-only ``ADJUST_IN`` or
``ADJUST_OUT``. This module is read-only: it mutates the in-memory chain rows so
the preview shows the post-adjustment closing balance and never writes to the
database or the network.
"""

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models.operation import Operation
from app.providers.broker import ParsedReport, Section
from app.services.broker_import_models import (
    AdjustmentDirection,
    AdjustmentStatus,
    AssetResolution,
    BrokerAdjustmentPreview,
    BrokerChainRow,
    BrokerImportIssue,
    ChainStatus,
    PreviewIssueCode,
    adjustment_external_id,
)
from app.services.broker_import_resolver import AssetResolver, ReportIdentifiers

__all__ = ["build_adjustments"]

_NO_ADJUSTMENT_STATUSES = frozenset(
    (
        ChainStatus.MISSING_IN_DB,
        ChainStatus.EXTRA_IN_DB,
        ChainStatus.OVERSOLD,
        ChainStatus.UNSUPPORTED,
    )
)


def build_adjustments(
    session: Session,
    report: ParsedReport,
    rows: list[BrokerChainRow],
    *,
    broker_key: str,
    identifiers: ReportIdentifiers,
    resolver: AssetResolver,
) -> tuple[list[BrokerAdjustmentPreview], list[BrokerImportIssue]]:
    """Derive adjustments from reconciled rows and update their closing values."""

    adjustments: list[BrokerAdjustmentPreview] = []
    issues: list[BrokerImportIssue] = []

    for row in rows:
        if identifiers.is_fund(row.code, row.isin, row.name):
            continue
        if row.status in _NO_ADJUSTMENT_STATUSES:
            continue
        if row.opening_db != row.opening_report:
            continue
        if row.opening_report + row.credited - row.debited != row.report_closing:
            # The 3.1 identity is broken. The chain already reports
            # BALANCE_INCONSISTENT; an adjustment would hide the report bug.
            continue
        if (
            row.opening_report == 0
            and row.credited == 0
            and row.debited == 0
            and row.report_closing == 0
            and row.deals_net != 0
        ):
            # A deal without a 3.1 balance row is a chain error, not a
            # corporate action: never mask it with an adjustment.
            continue

        diff = row.report_closing - row.computed_closing
        if diff == 0:
            continue

        direction = AdjustmentDirection.IN if diff > 0 else AdjustmentDirection.OUT
        quantity = abs(diff)
        reason = _reason(row, direction)
        resolved = identifiers.resolve(row.code)
        code = (resolved.code or row.code).strip().upper()
        isin = row.isin or resolved.isin
        type_hint = identifiers.asset_type_hint(code, isin) or identifiers.asset_type_hint(
            row.code, row.isin
        )
        asset_id, resolution = resolver.resolve_adjustment(code, isin, type_hint)
        external_id = adjustment_external_id(broker_key, report.period_to, isin, code, direction)
        already_applied = (
            session.scalar(
                select(Operation.id).where(Operation.external_id == external_id).limit(1)
            )
            is not None
        )

        status = AdjustmentStatus.PLANNED
        if already_applied:
            status = AdjustmentStatus.ALREADY_APPLIED
            row.computed_closing = row.report_closing
            row.status = ChainStatus.OK
            row.severity = None
            row.reason = "Остатки совпадают (корректировка уже применена)"
        elif direction is AdjustmentDirection.OUT and quantity > max(row.computed_closing, 0):
            status = AdjustmentStatus.ERROR
            message = (
                f"Корректировка списания {quantity} по {code} уводит позицию "
                f"в минус: доступно {max(row.computed_closing, 0)}"
            )
            row.status = ChainStatus.OVERSOLD
            row.severity = "error"
            row.reason = message
            issues.append(
                BrokerImportIssue(
                    severity="error",
                    code=PreviewIssueCode.ADJUSTMENT_OVERSOLD,
                    section=Section.BALANCES.value,
                    row_number=None,
                    message=message,
                    details={
                        "isin": isin,
                        "code": code,
                        "requested": quantity,
                        "available": max(row.computed_closing, 0),
                    },
                )
            )
        elif resolution is AssetResolution.UNRESOLVED:
            status = AdjustmentStatus.UNRESOLVED
            message = f"Корректировка по {code} не сопоставлена с активом"
            row.status = ChainStatus.ADJUSTMENT_UNRESOLVED
            row.severity = "warning"
            row.reason = message
            issues.append(
                BrokerImportIssue(
                    severity="error",
                    code=PreviewIssueCode.ADJUSTMENT_UNRESOLVED,
                    section=Section.BALANCES.value,
                    row_number=None,
                    message=message,
                    details={"isin": isin, "code": code, "direction": direction.value},
                )
            )
        else:
            row.computed_closing = row.report_closing
            row.status = ChainStatus.OK
            row.severity = None
            row.reason = "Остатки совпадают (учтена корректировка по 3.1)"

        adjustments.append(
            BrokerAdjustmentPreview(
                isin=isin,
                code=code,
                name=row.name,
                direction=direction,
                quantity=quantity,
                reason=reason,
                asset_resolution=resolution,
                asset_id=asset_id,
                status=status,
                note=reason,
            )
        )

    return adjustments, issues


def _reason(row: BrokerChainRow, direction: AdjustmentDirection) -> str:
    if direction is AdjustmentDirection.IN:
        movement = f"зачислено {row.credited}, списано {row.debited}, сделки {row.deals_net:+d}"
    else:
        movement = f"списано {row.debited}, зачислено {row.credited}, сделки {row.deals_net:+d}"
    return f"Корпоративное действие/перевод/сплит по 3.1: {movement}"
