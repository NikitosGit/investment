"""Preview orchestration for the broker import (plan §7, §8).

The builder ties resolution, deal planning and chain reconciliation together
and produces the public :class:`BrokerImportPreview`. It runs entirely under
``Session.no_autoflush`` and never writes to the database or the network.
"""

from collections.abc import Mapping
from dataclasses import dataclass

from sqlalchemy.orm import Session

from app.providers.broker import ParsedIssue, ParsedReport, Section
from app.services.broker_import_adjustments import build_adjustments
from app.services.broker_import_chain import ChainReconciler
from app.services.broker_import_models import (
    AdjustmentDirection,
    AdjustmentStatus,
    AssetResolution,
    BrokerAdjustmentPreview,
    BrokerAssetPreview,
    BrokerChainRow,
    BrokerDealPreview,
    BrokerImportCounts,
    BrokerImportIssue,
    BrokerImportPreview,
    ChainStatus,
    DealStatus,
    PreviewIssueCode,
    Severity,
    broker_key,
)
from app.services.broker_import_resolver import (
    AssetResolver,
    DealPlan,
    DealPlanner,
    LocalAssets,
    ReportIdentifiers,
)

__all__ = ["build_preview"]

_ERROR_SEVERITY: Severity = "error"

_RESOLUTION_RANK: dict[AssetResolution, int] = {
    AssetResolution.UNRESOLVED: 0,
    AssetResolution.UNSUPPORTED: 1,
    AssetResolution.WILL_CREATE: 2,
    AssetResolution.EXISTING: 3,
    AssetResolution.ALIAS: 4,
}

_CHAIN_ISSUE_CODES: dict[ChainStatus, PreviewIssueCode] = {
    ChainStatus.MISMATCH: PreviewIssueCode.CHAIN_MISMATCH,
    ChainStatus.MISSING_IN_DB: PreviewIssueCode.CHAIN_MISSING_IN_DB,
    ChainStatus.EXTRA_IN_DB: PreviewIssueCode.CHAIN_EXTRA_IN_DB,
    ChainStatus.OVERSOLD: PreviewIssueCode.CHAIN_OVERSOLD,
    ChainStatus.UNSUPPORTED: PreviewIssueCode.CHAIN_UNSUPPORTED,
    ChainStatus.CORPORATE_ACTION: PreviewIssueCode.CHAIN_CORPORATE_ACTION,
    ChainStatus.ADJUSTMENT_UNRESOLVED: PreviewIssueCode.ADJUSTMENT_UNRESOLVED,
    ChainStatus.OK: PreviewIssueCode.DELISTED_OR_FOREIGN_CLOSED,
}

_CONFIRMATION_STATUSES = frozenset((ChainStatus.CORPORATE_ACTION, ChainStatus.UNSUPPORTED))


def build_preview(
    session: Session,
    report: ParsedReport,
    *,
    asset_map: Mapping[str, int] | None = None,
) -> BrokerImportPreview:
    """Build a read-only preview of ``report`` against the current database.

    ``asset_map`` is an optional manual mapping of report codes to local asset
    ids. It takes priority over aliases and local lookup, so a preview can be
    rebuilt exactly as commit will resolve it. No flushing, commit or rollback
    is performed; ``no_autoflush`` keeps the caller's pending changes
    untouched. The report is never modified.
    """

    with session.no_autoflush:
        return _PreviewBuilder(session, report, asset_map=asset_map).build()


@dataclass(slots=True)
class _AssetAccumulator:
    """Aggregated asset preview for one ``(code, board)`` pair."""

    code: str
    name: str
    isin: str | None
    board: str | None
    status: AssetResolution
    asset_id: int | None = None
    deal_count: int = 0
    final_quantity: int | None = None
    closed: bool = False


class _PreviewBuilder:
    """Single-use builder that keeps orchestration out of the public API."""

    def __init__(
        self,
        session: Session,
        report: ParsedReport,
        *,
        asset_map: Mapping[str, int] | None = None,
    ) -> None:
        self._session = session
        self._report = report
        self._broker_key = broker_key(report)
        self._identifiers = ReportIdentifiers(report)
        self._assets = LocalAssets(session)
        self._resolver = AssetResolver(session, self._broker_key, self._assets, asset_map=asset_map)
        self._planner = DealPlanner(
            session,
            report,
            broker_key=self._broker_key,
            identifiers=self._identifiers,
            assets=self._assets,
            resolver=self._resolver,
        )
        self._reconciler = ChainReconciler(
            session,
            report,
            identifiers=self._identifiers,
            assets=self._assets,
        )

    def build(self) -> BrokerImportPreview:
        plans = self._planner.plan_all()
        self._planner.attach_manual_duplicate_warnings(plans)
        chain = self._reconciler.build(plans)
        adjustments, adjustment_issues = build_adjustments(
            self._session,
            self._report,
            chain,
            broker_key=self._broker_key,
            identifiers=self._identifiers,
            resolver=self._resolver,
        )
        assets = self._build_assets(plans, adjustments)

        parser_issues = [_convert_parsed_issue(issue) for issue in self._report.issues]
        issues: list[BrokerImportIssue] = list(parser_issues)
        issues.extend(issue for plan in plans for issue in plan.issues)
        issues.extend(self._reconciler.issues)
        issues.extend(adjustment_issues)
        issues.extend(self._chain_issues(chain))
        for asset in assets:
            if (
                asset.closed
                and asset.asset_id is None
                and asset.status in (AssetResolution.WILL_CREATE, AssetResolution.UNRESOLVED)
            ):
                issues.append(
                    BrokerImportIssue(
                        severity="warning",
                        code=PreviewIssueCode.DELISTED_OR_FOREIGN_CLOSED,
                        section=Section.ASSETS.value,
                        row_number=None,
                        message=(
                            f"{asset.code}: итоговый остаток 0; если MOEX не найдёт бумагу, "
                            "сделки будут пропущены"
                        ),
                        details={
                            "code": asset.code,
                            "isin": asset.isin,
                            "final_quantity": asset.final_quantity,
                        },
                    )
                )
        if not self._report.deals and not adjustments:
            issues.append(
                BrokerImportIssue(
                    severity="error",
                    code=PreviewIssueCode.NO_DEALS,
                    section=Section.DEALS.value,
                    row_number=None,
                    message="В отчёте нет сделок: импортировать нечего",
                    details={},
                )
            )

        deals = [self._deal_preview(plan) for plan in plans]
        counts = BrokerImportCounts(
            deals_total=len(deals),
            deals_importable=sum(1 for plan in plans if plan.status is DealStatus.IMPORT),
            deals_duplicate=sum(1 for plan in plans if plan.status is DealStatus.DUPLICATE),
            deals_skipped=sum(1 for plan in plans if plan.status is DealStatus.SKIPPED),
            deals_error=sum(1 for plan in plans if plan.status is DealStatus.ERROR),
            assets_total=len(assets),
            issues_error=sum(1 for issue in issues if issue.severity == "error"),
            issues_warning=sum(1 for issue in issues if issue.severity == "warning"),
            parse_issues_error=sum(1 for issue in parser_issues if issue.severity == "error"),
            adjustments_total=len(adjustments),
            adjustments_in=sum(
                1 for item in adjustments if item.direction is AdjustmentDirection.IN
            ),
            adjustments_out=sum(
                1 for item in adjustments if item.direction is AdjustmentDirection.OUT
            ),
            adjustments_skipped=sum(
                1 for item in adjustments if item.status is AdjustmentStatus.SKIPPED
            ),
            adjustments_duplicate=sum(
                1 for item in adjustments if item.status is AdjustmentStatus.ALREADY_APPLIED
            ),
            adjustments_error=sum(
                1
                for item in adjustments
                if item.status in (AdjustmentStatus.ERROR, AdjustmentStatus.UNRESOLVED)
            ),
        )
        chain_ok = all(row.severity != _ERROR_SEVERITY for row in chain)
        adjustments_ready = all(
            item.status in (AdjustmentStatus.PLANNED, AdjustmentStatus.ALREADY_APPLIED)
            for item in adjustments
        )
        can_commit = chain_ok and counts.issues_error == 0 and adjustments_ready
        requires_confirmation = any(row.status in _CONFIRMATION_STATUSES for row in chain)

        return BrokerImportPreview(
            broker=self._report.broker,
            broker_key=self._broker_key,
            broker_raw=self._report.broker_raw,
            period_from=self._report.period_from,
            period_to=self._report.period_to,
            report_date=self._report.report_date,
            counts=counts,
            deals=deals,
            assets=assets,
            adjustments=adjustments,
            chain=chain,
            issues=issues,
            chain_ok=chain_ok,
            can_commit=can_commit,
            requires_confirmation=requires_confirmation,
        )

    @staticmethod
    def _deal_preview(plan: DealPlan) -> BrokerDealPreview:
        deal = plan.deal
        return BrokerDealPreview(
            row_number=deal.row_number,
            trade_number=deal.trade_number,
            trade_date=deal.trade_date,
            trade_time=deal.trade_time,
            side=deal.side,
            code=plan.code,
            asset_name=deal.asset_name,
            isin=plan.isin,
            board=deal.board,
            quantity=deal.quantity,
            price=deal.price,
            price_currency=deal.price_currency,
            amount_no_akd=deal.amount_no_akd,
            akd=deal.akd,
            amount_total=deal.amount_total,
            settlement_currency=deal.settlement_currency,
            external_id=plan.external_id,
            status=plan.status,
            reason=plan.reason,
            asset_id=plan.asset_id,
            asset_resolution=plan.resolution,
            issues=list(plan.issues),
        )

    def _build_assets(
        self,
        plans: list[DealPlan],
        adjustments: list[BrokerAdjustmentPreview],
    ) -> list[BrokerAssetPreview]:
        final_by_code: dict[str, int] = {}
        final_by_isin: dict[str, int] = {}
        for balance in self._report.balances:
            code = balance.code.strip().upper()
            isin = (balance.isin or "").strip().upper()
            if code:
                final_by_code[code] = final_by_code.get(code, 0) + balance.outgoing
            if isin:
                final_by_isin[isin] = final_by_isin.get(isin, 0) + balance.outgoing

        accumulated: dict[tuple[str, str], _AssetAccumulator] = {}
        for plan in plans:
            code = plan.code or plan.deal.code.strip().upper()
            if not code:
                continue
            board = (plan.deal.board or "").strip().upper() or None
            status = plan.resolution or AssetResolution.UNRESOLVED
            key = (code, board or "")
            current = accumulated.get(key)
            if current is None:
                accumulated[key] = _AssetAccumulator(
                    code=code,
                    name=plan.deal.asset_name,
                    isin=plan.isin,
                    board=board,
                    status=status,
                    asset_id=plan.asset_id,
                    deal_count=1,
                )
                continue
            current.deal_count += 1
            if not current.name:
                current.name = plan.deal.asset_name
            if current.isin is None:
                current.isin = plan.isin
            if current.asset_id is None:
                current.asset_id = plan.asset_id
            if _RESOLUTION_RANK[status] > _RESOLUTION_RANK[current.status]:
                current.status = status

        known_codes = {item.code for item in accumulated.values()}
        for adjustment in adjustments:
            code = adjustment.code.strip().upper()
            if not code or code in known_codes:
                continue
            if adjustment.asset_resolution not in (
                AssetResolution.EXISTING,
                AssetResolution.ALIAS,
                AssetResolution.WILL_CREATE,
            ):
                continue
            accumulated[(code, "")] = _AssetAccumulator(
                code=code,
                name=adjustment.name,
                isin=adjustment.isin,
                board=None,
                status=adjustment.asset_resolution,
                asset_id=adjustment.asset_id,
                deal_count=0,
            )
            known_codes.add(code)

        for item in accumulated.values():
            final_quantity = final_by_code.get(item.code)
            if final_quantity is None and item.isin:
                final_quantity = final_by_isin.get(item.isin.strip().upper())
            item.final_quantity = final_quantity
            item.closed = final_quantity is not None and final_quantity == 0

        return [
            BrokerAssetPreview(
                code=item.code,
                name=item.name,
                isin=item.isin,
                board=item.board,
                status=item.status,
                deal_count=item.deal_count,
                asset_id=item.asset_id,
                final_quantity=item.final_quantity,
                closed=item.closed,
            )
            for item in sorted(accumulated.values(), key=lambda item: (item.code, item.board or ""))
        ]

    def _chain_issues(self, rows: list[BrokerChainRow]) -> list[BrokerImportIssue]:
        issues: list[BrokerImportIssue] = []
        for row in rows:
            if row.severity is None:
                continue
            issues.append(
                BrokerImportIssue(
                    severity=row.severity,
                    code=_CHAIN_ISSUE_CODES[row.status],
                    section=Section.BALANCES.value,
                    row_number=None,
                    message=row.reason,
                    details={
                        "isin": row.isin,
                        "code": row.code,
                        "opening_db": row.opening_db,
                        "opening_report": row.opening_report,
                        "credited": row.credited,
                        "debited": row.debited,
                        "deals_net": row.deals_net,
                        "non_deal_net": row.non_deal_net,
                        "computed_closing": row.computed_closing,
                        "report_closing": row.report_closing,
                    },
                )
            )
        return issues


def _convert_parsed_issue(issue: ParsedIssue) -> BrokerImportIssue:
    return BrokerImportIssue(
        severity=issue.severity,
        code=str(issue.code),
        section=str(issue.section),
        row_number=issue.row_number,
        message=issue.message,
        details=dict(issue.details),
    )
