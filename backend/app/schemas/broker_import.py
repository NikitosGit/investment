"""Broker import API schemas (plan §9).

The preview is a read-only projection of the parser and import service, so the
schemas mirror the public dataclasses from
:mod:`app.services.broker_import_models` without exposing ORM objects.

Money and prices cross the API boundary as fixed strings, like the rest of the
API: amounts use two decimals and unit prices use six. Dates are ``date``
objects and statuses are :class:`~enum.StrEnum` values.

``external_id`` is intentionally returned for preview deals: it is the opaque
idempotency key (``broker:{broker}:{trade_number}``) that explains why a row is
marked as a duplicate and helps diagnosing repeated imports. It contains no
personal data and is never user-editable.
"""

from datetime import date, time
from decimal import Decimal
from typing import Any, Self

from app.core.enums import OperationType, PriceType
from app.core.money import format_money, format_price, rubles_to_kopecks, rubles_to_micro
from app.schemas.common import ApiModel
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
    BrokerImportResult,
    ChainStatus,
    DealStatus,
    Severity,
)

__all__ = [
    "BrokerAdjustmentOut",
    "BrokerAssetOut",
    "BrokerChainRowOut",
    "BrokerDealOut",
    "BrokerImportCommitOut",
    "BrokerImportCountsOut",
    "BrokerImportIssueOut",
    "BrokerImportPeriodOut",
    "BrokerImportPreviewOut",
]


def _format_money(value: Decimal) -> str:
    """Format a ruble amount as a fixed two-decimal string."""

    return format_money(rubles_to_kopecks(value))


def _format_price(value: Decimal) -> str:
    """Format a unit price (RUB or percent) with six decimals."""

    return format_price(rubles_to_micro(value))


class BrokerImportIssueOut(ApiModel):
    """One report, deal or chain problem surfaced by the preview."""

    severity: Severity
    code: str
    section: str
    row_number: int | None
    message: str
    details: dict[str, Any]

    @classmethod
    def from_issue(cls, issue: BrokerImportIssue) -> Self:
        return cls(
            severity=issue.severity,
            code=issue.code,
            section=issue.section,
            row_number=issue.row_number,
            message=issue.message,
            details=dict(issue.details),
        )


class BrokerDealOut(ApiModel):
    """A parsed deal enriched with the import decision."""

    row_number: int
    trade_number: str
    trade_date: date
    trade_time: time | None
    side: OperationType
    code: str
    asset_name: str
    isin: str | None
    board: str | None
    quantity: int
    price: str
    price_currency: PriceType
    amount_no_akd: str
    akd: str
    amount_total: str
    settlement_currency: str | None
    external_id: str
    status: DealStatus
    reason: str | None
    asset_id: int | None
    asset_resolution: AssetResolution | None
    issues: list[BrokerImportIssueOut]

    @classmethod
    def from_deal(cls, deal: BrokerDealPreview) -> Self:
        return cls(
            row_number=deal.row_number,
            trade_number=deal.trade_number,
            trade_date=deal.trade_date,
            trade_time=deal.trade_time,
            side=deal.side,
            code=deal.code,
            asset_name=deal.asset_name,
            isin=deal.isin,
            board=deal.board,
            quantity=deal.quantity,
            price=_format_price(deal.price),
            price_currency=deal.price_currency,
            amount_no_akd=_format_money(deal.amount_no_akd),
            akd=_format_money(deal.akd),
            amount_total=_format_money(deal.amount_total),
            settlement_currency=deal.settlement_currency,
            external_id=deal.external_id,
            status=deal.status,
            reason=deal.reason,
            asset_id=deal.asset_id,
            asset_resolution=deal.asset_resolution,
            issues=[BrokerImportIssueOut.from_issue(issue) for issue in deal.issues],
        )


class BrokerAssetOut(ApiModel):
    """One unique ``(code, board)`` pair and its resolution."""

    code: str
    name: str
    isin: str | None
    board: str | None
    status: AssetResolution
    deal_count: int
    asset_id: int | None
    final_quantity: int | None
    closed: bool

    @classmethod
    def from_asset(cls, asset: BrokerAssetPreview) -> Self:
        return cls(
            code=asset.code,
            name=asset.name,
            isin=asset.isin,
            board=asset.board,
            status=asset.status,
            deal_count=asset.deal_count,
            asset_id=asset.asset_id,
            final_quantity=asset.final_quantity,
            closed=asset.closed,
        )


class BrokerAdjustmentOut(ApiModel):
    """A quantity-only 3.1 reconciliation entry."""

    isin: str | None
    code: str
    name: str
    direction: AdjustmentDirection
    quantity: int
    reason: str
    asset_resolution: AssetResolution | None
    asset_id: int | None
    status: AdjustmentStatus
    note: str | None

    @classmethod
    def from_adjustment(cls, item: BrokerAdjustmentPreview) -> Self:
        return cls(
            isin=item.isin,
            code=item.code,
            name=item.name,
            direction=item.direction,
            quantity=item.quantity,
            reason=item.reason,
            asset_resolution=item.asset_resolution,
            asset_id=item.asset_id,
            status=item.status,
            note=item.note,
        )


class BrokerChainRowOut(ApiModel):
    """Opening/closing reconciliation for one ISIN."""

    isin: str | None
    code: str
    name: str
    opening_db: int
    opening_report: int
    credited: int
    debited: int
    deals_net: int
    non_deal_net: int
    computed_closing: int
    report_closing: int
    status: ChainStatus
    severity: Severity | None
    reason: str

    @classmethod
    def from_row(cls, row: BrokerChainRow) -> Self:
        return cls(
            isin=row.isin,
            code=row.code,
            name=row.name,
            opening_db=row.opening_db,
            opening_report=row.opening_report,
            credited=row.credited,
            debited=row.debited,
            deals_net=row.deals_net,
            non_deal_net=row.non_deal_net,
            computed_closing=row.computed_closing,
            report_closing=row.report_closing,
            status=row.status,
            severity=row.severity,
            reason=row.reason,
        )


class BrokerImportCountsOut(ApiModel):
    """Aggregated preview counters."""

    deals_total: int
    deals_importable: int
    deals_import: int
    deals_duplicate: int
    deals_skipped: int
    deals_error: int
    assets_total: int
    issues_error: int
    issues_warning: int
    parse_issues_error: int
    adjustments_total: int
    adjustments_in: int
    adjustments_out: int
    adjustments_skipped: int
    adjustments_duplicate: int
    adjustments_error: int

    @classmethod
    def from_counts(cls, counts: BrokerImportCounts) -> Self:
        return cls(
            deals_total=counts.deals_total,
            deals_importable=counts.deals_importable,
            deals_import=counts.deals_import,
            deals_duplicate=counts.deals_duplicate,
            deals_skipped=counts.deals_skipped,
            deals_error=counts.deals_error,
            assets_total=counts.assets_total,
            issues_error=counts.issues_error,
            issues_warning=counts.issues_warning,
            parse_issues_error=counts.parse_issues_error,
            adjustments_total=counts.adjustments_total,
            adjustments_in=counts.adjustments_in,
            adjustments_out=counts.adjustments_out,
            adjustments_skipped=counts.adjustments_skipped,
            adjustments_duplicate=counts.adjustments_duplicate,
            adjustments_error=counts.adjustments_error,
        )


class BrokerImportPeriodOut(ApiModel):
    """Report period and generation date."""

    date_from: date
    date_to: date
    report_date: date | None


class BrokerImportPreviewOut(ApiModel):
    """Everything the UI needs to render a broker report preview."""

    broker: str
    broker_key: str
    broker_raw: str | None
    period: BrokerImportPeriodOut
    counts: BrokerImportCountsOut
    deals: list[BrokerDealOut]
    assets: list[BrokerAssetOut]
    adjustments: list[BrokerAdjustmentOut]
    chain: list[BrokerChainRowOut]
    issues: list[BrokerImportIssueOut]
    chain_ok: bool
    can_commit: bool
    requires_confirmation: bool
    sha256: str

    @classmethod
    def from_preview(cls, preview: BrokerImportPreview, *, sha256: str) -> Self:
        return cls(
            broker=preview.broker,
            broker_key=preview.broker_key,
            broker_raw=preview.broker_raw,
            period=BrokerImportPeriodOut(
                date_from=preview.period_from,
                date_to=preview.period_to,
                report_date=preview.report_date,
            ),
            counts=BrokerImportCountsOut.from_counts(preview.counts),
            deals=[BrokerDealOut.from_deal(deal) for deal in preview.deals],
            assets=[BrokerAssetOut.from_asset(asset) for asset in preview.assets],
            adjustments=[BrokerAdjustmentOut.from_adjustment(item) for item in preview.adjustments],
            chain=[BrokerChainRowOut.from_row(row) for row in preview.chain],
            issues=[BrokerImportIssueOut.from_issue(issue) for issue in preview.issues],
            chain_ok=preview.chain_ok,
            can_commit=preview.can_commit,
            requires_confirmation=preview.requires_confirmation,
            sha256=sha256,
        )


class BrokerImportCommitOut(ApiModel):
    """Summary of a committed import."""

    imported_deals: int
    skipped_deals: int
    duplicate_deals: int
    adjustments_created: int
    adjustments_skipped: int
    created_assets: int
    aliases_saved: int
    first_trade_date: date | None
    quotes_refresh_required: bool
    warnings: list[str]
    chain_ok: bool
    requires_confirmation: bool

    @classmethod
    def from_result(cls, result: BrokerImportResult) -> Self:
        return cls(
            imported_deals=result.imported_deals,
            skipped_deals=result.skipped_deals,
            duplicate_deals=result.duplicate_deals,
            adjustments_created=result.adjustments_created,
            adjustments_skipped=result.adjustments_skipped,
            created_assets=result.created_assets,
            aliases_saved=result.aliases_saved,
            first_trade_date=result.first_trade_date,
            quotes_refresh_required=result.quotes_refresh_required,
            warnings=list(result.warnings),
            chain_ok=result.chain_ok,
            requires_confirmation=result.requires_confirmation,
        )
