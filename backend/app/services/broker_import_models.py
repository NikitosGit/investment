"""Public contract of the broker import preview (plan §7, §8, §9).

The dataclasses are API-friendly: every value is a string, integer, date,
:class:`~decimal.Decimal` or another dataclass. No ORM objects leak out, so
stage 3 can serialize the preview without touching the session.
"""

import hashlib
import re
from dataclasses import dataclass, field
from datetime import date, time
from decimal import Decimal
from enum import StrEnum
from typing import Any, Literal

from app.core.enums import OperationType, PriceType
from app.providers.broker import ParsedDeal, ParsedReport

__all__ = [
    "AdjustmentDirection",
    "AdjustmentStatus",
    "AssetResolution",
    "BrokerAdjustmentPreview",
    "BrokerAssetPreview",
    "BrokerChainRow",
    "BrokerDealPreview",
    "BrokerImportCounts",
    "BrokerImportIssue",
    "BrokerImportPreview",
    "BrokerImportResult",
    "ChainStatus",
    "DealStatus",
    "PreviewIssueCode",
    "Severity",
    "adjustment_external_id",
    "alias_code",
    "broker_key",
    "external_id_for",
]

type Severity = Literal["warning", "error"]

_EXTERNAL_ID_LIMIT = 128
_ALIAS_CODE_LIMIT = 64
_MAX_BROKER_SLUG = 32
_TBANK_PATTERN = re.compile(r"(?<![a-zа-я0-9])(?:тбанк|т-банк|тинькофф|tinkoff|tcs)(?![a-zа-я0-9])")
_SLUG_PATTERN = re.compile(r"[^0-9a-zа-я]+")


class DealStatus(StrEnum):
    """Import decision for a single deal."""

    IMPORT = "IMPORT"
    DUPLICATE = "DUPLICATE"
    SKIPPED = "SKIPPED"
    ERROR = "ERROR"


class AssetResolution(StrEnum):
    """How a broker code maps to a local asset."""

    EXISTING = "EXISTING"
    WILL_CREATE = "WILL_CREATE"
    UNRESOLVED = "UNRESOLVED"
    UNSUPPORTED = "UNSUPPORTED"
    ALIAS = "ALIAS"


class AdjustmentDirection(StrEnum):
    """Direction of a 3.1 reconciliation adjustment."""

    IN = "IN"
    OUT = "OUT"


class AdjustmentStatus(StrEnum):
    """Readiness of a planned 3.1 adjustment."""

    PLANNED = "PLANNED"
    ALREADY_APPLIED = "ALREADY_APPLIED"
    UNRESOLVED = "UNRESOLVED"
    SKIPPED = "SKIPPED"
    ERROR = "ERROR"


class ChainStatus(StrEnum):
    """Reconciliation verdict for one ISIN.

    ``TRANSFER`` is reserved for API compatibility. Transfers between codes of
    one ISIN net out during ISIN aggregation, so the reconciler never emits it;
    a genuine aggregate discrepancy is an error.
    """

    OK = "OK"
    MISMATCH = "MISMATCH"
    MISSING_IN_DB = "MISSING_IN_DB"
    EXTRA_IN_DB = "EXTRA_IN_DB"
    OVERSOLD = "OVERSOLD"
    UNSUPPORTED = "UNSUPPORTED"
    CORPORATE_ACTION = "CORPORATE_ACTION"
    ADJUSTMENT_UNRESOLVED = "ADJUSTMENT_UNRESOLVED"
    TRANSFER = "TRANSFER"


class PreviewIssueCode(StrEnum):
    """Stable codes produced by the preview itself."""

    DEAL_SKIPPED = "DEAL_SKIPPED"
    DUPLICATE_IN_FILE = "DUPLICATE_IN_FILE"
    MANUAL_DUPLICATE = "MANUAL_DUPLICATE"
    PRICE_TYPE_UNSUPPORTED = "PRICE_TYPE_UNSUPPORTED"
    ASSET_UNRESOLVED = "ASSET_UNRESOLVED"
    ASSET_IDENTIFIED_BY_ISIN = "ASSET_IDENTIFIED_BY_ISIN"
    INSUFFICIENT_QUANTITY = "INSUFFICIENT_QUANTITY"
    NO_DEALS = "NO_DEALS"
    BALANCE_INCONSISTENT = "BALANCE_INCONSISTENT"
    CHAIN_MISMATCH = "CHAIN_MISMATCH"
    CHAIN_MISSING_IN_DB = "CHAIN_MISSING_IN_DB"
    CHAIN_EXTRA_IN_DB = "CHAIN_EXTRA_IN_DB"
    CHAIN_OVERSOLD = "CHAIN_OVERSOLD"
    CHAIN_UNSUPPORTED = "CHAIN_UNSUPPORTED"
    CHAIN_CORPORATE_ACTION = "CHAIN_CORPORATE_ACTION"
    CHAIN_ISIN_MISSING = "CHAIN_ISIN_MISSING"
    POSITION_REPLAY_FAILED = "POSITION_REPLAY_FAILED"
    VENUE_MAPPED = "VENUE_MAPPED"
    ADJUSTMENT_UNRESOLVED = "ADJUSTMENT_UNRESOLVED"
    ADJUSTMENT_OVERSOLD = "ADJUSTMENT_OVERSOLD"
    DELISTED_OR_FOREIGN_CLOSED = "DELISTED_OR_FOREIGN_CLOSED"


@dataclass(slots=True)
class BrokerImportIssue:
    """One report, deal or chain problem surfaced by the preview."""

    severity: Severity
    code: str
    section: str
    row_number: int | None
    message: str
    details: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class BrokerDealPreview:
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
    price: Decimal
    price_currency: PriceType
    amount_no_akd: Decimal
    akd: Decimal
    amount_total: Decimal
    settlement_currency: str | None
    external_id: str
    status: DealStatus
    reason: str | None
    asset_id: int | None
    asset_resolution: AssetResolution | None
    issues: list[BrokerImportIssue] = field(default_factory=list)


@dataclass(slots=True)
class BrokerAssetPreview:
    """One unique ``(code, board)`` pair and its resolution."""

    code: str
    name: str
    isin: str | None
    board: str | None
    status: AssetResolution
    deal_count: int
    asset_id: int | None = None
    final_quantity: int | None = None
    closed: bool = False


@dataclass(slots=True)
class BrokerAdjustmentPreview:
    """A quantity-only reconciliation entry derived from section 3.1."""

    isin: str | None
    code: str
    name: str
    direction: AdjustmentDirection
    quantity: int
    reason: str
    asset_resolution: AssetResolution | None
    asset_id: int | None
    status: AdjustmentStatus
    note: str | None = None


@dataclass(slots=True)
class BrokerChainRow:
    """Opening/closing reconciliation for one ISIN.

    ``severity`` is ``None`` only for ``OK`` rows. ``non_deal_net`` is the part
    of the 3.1 movement that is not explained by imported deals, which is how
    corporate actions (for example ``OZONold -> OZON``) are detected.
    """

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


@dataclass(slots=True)
class BrokerImportCounts:
    """Aggregated preview counters."""

    deals_total: int
    deals_importable: int
    deals_duplicate: int
    deals_skipped: int
    deals_error: int
    assets_total: int
    issues_error: int
    issues_warning: int
    parse_issues_error: int
    adjustments_total: int = 0
    adjustments_in: int = 0
    adjustments_out: int = 0
    adjustments_skipped: int = 0
    adjustments_duplicate: int = 0
    adjustments_error: int = 0

    @property
    def deals_import(self) -> int:
        """Backward-compatible alias of :attr:`deals_importable`."""

        return self.deals_importable


@dataclass(slots=True)
class BrokerImportPreview:
    """Everything the API needs to render a preview (plan §9)."""

    broker: str
    broker_key: str
    broker_raw: str | None
    period_from: date
    period_to: date
    report_date: date | None
    counts: BrokerImportCounts
    deals: list[BrokerDealPreview]
    assets: list[BrokerAssetPreview]
    adjustments: list[BrokerAdjustmentPreview]
    chain: list[BrokerChainRow]
    issues: list[BrokerImportIssue]
    chain_ok: bool
    can_commit: bool
    requires_confirmation: bool


@dataclass(slots=True)
class BrokerImportResult:
    """Summary of a committed import (plan §8).

    ``first_trade_date`` is ``None`` when nothing was inserted (a repeated
    import is a successful no-op). ``warnings`` keeps the human-readable
    preview warnings that did not block the import.
    """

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


def broker_key(report: ParsedReport) -> str:
    """Return a stable broker key independent of the legal entity form.

    T-Bank and its old Tinkoff brand collapse to the canonical ``tbank``. Any
    other broker becomes a lowercase slug of its canonical name (falling back
    to the raw header) so ``external_id`` does not change between reports.
    """

    for label in (report.broker, report.broker_raw):
        if label and _TBANK_PATTERN.search(label.casefold().replace("ё", "е")):
            return "tbank"

    source = (report.broker or report.broker_raw or "").strip().casefold().replace("ё", "е")
    slug = _SLUG_PATTERN.sub("_", source).strip("_") or "unknown"
    if len(slug) > _MAX_BROKER_SLUG:
        digest = hashlib.sha256(slug.encode("utf-8")).hexdigest()[:8]
        slug = f"{slug[: _MAX_BROKER_SLUG - len(digest) - 1]}_{digest}"
    return slug


def alias_code(code: str) -> str:
    """Return the normalized alias code that fits ``VARCHAR(64)``.

    Long report codes keep a stable prefix and gain a SHA-256 suffix, so two
    different long codes cannot collapse into the same alias after truncation.
    """

    normalized = code.strip().upper()
    if len(normalized) <= _ALIAS_CODE_LIMIT:
        return normalized
    digest = hashlib.sha256(normalized.encode("utf-8")).hexdigest()[:8]
    return f"{normalized[: _ALIAS_CODE_LIMIT - len(digest) - 1]}_{digest}"


def adjustment_external_id(
    broker_key: str,
    period_to: date,
    isin: str | None,
    code: str,
    direction: "AdjustmentDirection",
) -> str:
    """Return the stable idempotency key of one 3.1 adjustment."""

    identity = (isin or code).strip().upper()
    candidate = f"broker:adjust:{broker_key}:{period_to.isoformat()}:{identity}:{direction.value}"
    if len(candidate) <= _EXTERNAL_ID_LIMIT:
        return candidate
    digest = hashlib.sha256(candidate.encode("utf-8")).hexdigest()[:16]
    return f"{candidate[: _EXTERNAL_ID_LIMIT - len(digest) - 1]}:{digest}"


def external_id_for(broker_key: str, deal: ParsedDeal) -> str:
    """Return the idempotency key stored in ``operation.external_id``.

    ``operation.external_id`` is ``VARCHAR(128)``. Overlong keys (long legal
    broker names or trade numbers) keep a stable prefix and gain a SHA-256
    suffix, so the value always fits and stays deterministic.
    """

    candidate = f"broker:{broker_key}:{deal.trade_number}"
    if len(candidate) <= _EXTERNAL_ID_LIMIT:
        return candidate
    digest = hashlib.sha256(candidate.encode("utf-8")).hexdigest()[:16]
    return f"{candidate[: _EXTERNAL_ID_LIMIT - len(digest) - 1]}:{digest}"
