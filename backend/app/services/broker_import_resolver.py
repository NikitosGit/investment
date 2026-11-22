"""Broker code and asset resolution for the import preview.

The resolver is read-only: it loads aliases, local assets and existing
``external_id`` values once, then answers per-deal questions. It never calls
MOEX and never writes to the session.
"""

import re
from collections import defaultdict
from collections.abc import Mapping
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.enums import AssetType, OperationSource, OperationType, PriceType
from app.core.money import rubles_to_micro
from app.db.models.asset import Asset
from app.db.models.broker_alias import BrokerAssetAlias
from app.db.models.operation import Operation
from app.providers.broker import ParsedAssetInfo, ParsedDeal, ParsedReport, Section
from app.providers.moex import mapper
from app.services.broker_import_models import (
    AssetResolution,
    BrokerImportIssue,
    DealStatus,
    PreviewIssueCode,
    alias_code,
    external_id_for,
)

__all__ = [
    "AssetResolver",
    "DealPlan",
    "DealPlanner",
    "LocalAssets",
    "ReportIdentifiers",
    "is_fund",
    "is_supported_board",
]

_SUPPORTED_BOARDS = frozenset(mapper.BOARD_SPECS)
_PRICE_TYPES_BY_BOARD: dict[str, frozenset[PriceType]] = {
    "TQBR": frozenset((PriceType.RUB,)),
    "TQCB": frozenset((PriceType.RUB, PriceType.PERCENT)),
    "TQOB": frozenset((PriceType.RUB, PriceType.PERCENT)),
}
_FUND_BOARDS = frozenset(("TQTF",))
_FUND_MARKERS = ("пай", "паи", "паев", "etf", "бпиф", "фонд")
_ISIN_PATTERN = re.compile(r"^[A-Z]{2}[A-Z0-9]{9}[0-9]$")
_EXTERNAL_ID_CHUNK = 500


def is_supported_board(board: str | None) -> bool:
    return (board or "").strip().upper() in _SUPPORTED_BOARDS


def is_fund(*values: str | None) -> bool:
    """Return true for funds/ETFs by board, name, issuer type or code text."""

    for value in values:
        if not value:
            continue
        normalized = value.strip().casefold().replace("ё", "е")
        if normalized.upper() == "TQTF":
            return True
        if any(marker in normalized for marker in _FUND_MARKERS):
            return True
    return False


@dataclass(slots=True)
class CodeResolution:
    """Result of mapping a report code to a ticker and its ISIN."""

    code: str | None
    isin: str | None
    isin_only: bool = False


class ReportIdentifiers:
    """Indexes of the identifiers found in sections 3.1 and 4.1."""

    def __init__(self, report: ParsedReport) -> None:
        self._isin_by_code: dict[str, str] = {}
        self._codes_by_isin: dict[str, set[str]] = defaultdict(set)
        self._known_isins: set[str] = set()
        self._asset_info_by_code: dict[str, ParsedAssetInfo] = {}
        self._asset_info_by_isin: dict[str, ParsedAssetInfo] = {}
        self._name_by_code: dict[str, str] = {}
        for item in (*report.balances, *report.assets):
            code = item.code.strip().upper()
            isin = (item.isin or "").strip().upper()
            if code:
                self._name_by_code.setdefault(code, item.name)
            if isinstance(item, ParsedAssetInfo):
                if code:
                    self._asset_info_by_code.setdefault(code, item)
                if isin:
                    self._asset_info_by_isin.setdefault(isin, item)
            if not isin:
                continue
            self._known_isins.add(isin)
            if not code:
                continue
            self._isin_by_code.setdefault(code, isin)
            self._codes_by_isin[isin].add(code)

    def asset_info_for(self, code: str | None, isin: str | None) -> ParsedAssetInfo | None:
        if code:
            info = self._asset_info_by_code.get(code.strip().upper())
            if info is not None:
                return info
        if isin:
            return self._asset_info_by_isin.get(isin.strip().upper())
        return None

    def asset_type_hint(self, code: str | None, isin: str | None) -> AssetType | None:
        info = self.asset_info_for(code, isin)
        if info is None:
            return None
        text = " ".join(
            value.casefold().replace("ё", "е")
            for value in (info.type_text, info.name, info.code)
            if value
        )
        if "облигац" in text or "офз" in text:
            return AssetType.BOND
        if "акци" in text or "расписк" in text or "депозитар" in text:
            return AssetType.STOCK
        return None

    def is_fund(self, code: str | None, isin: str | None, name: str | None = None) -> bool:
        info = self.asset_info_for(code, isin)
        return is_fund(
            code,
            isin,
            name,
            self._name_by_code.get(code.strip().upper()) if code else None,
            info.name if info else None,
            info.type_text if info else None,
        )

    def isin_for(self, code: str) -> str | None:
        normalized = code.strip().upper()
        isin = self._isin_by_code.get(normalized)
        if isin is not None:
            return isin
        if _ISIN_PATTERN.match(normalized):
            return normalized
        return None

    def resolve(self, raw_code: str) -> CodeResolution:
        """Map an ISIN-like code to a ticker when 3.1/4.1 know it.

        MOEX tickers such as ``SU26221RMFS0`` match the ISIN shape but the
        report maps them to a different ISIN, so a mapped code is always kept.
        An unmapped ISIN is resolved to the ticker of the same ISIN when one
        exists; otherwise the ISIN itself is used when sections 3.1/4.1
        mention it. An unknown ISIN stays unresolved.
        """

        code = raw_code.strip().upper()
        mapped_isin = self._isin_by_code.get(code)
        if mapped_isin is not None and mapped_isin != code:
            return CodeResolution(code=code, isin=mapped_isin)
        if not _ISIN_PATTERN.match(code):
            return CodeResolution(code=code, isin=self.isin_for(code))

        candidates = sorted(
            (
                candidate
                for candidate in self._codes_by_isin.get(code, ())
                if not _ISIN_PATTERN.match(candidate)
            ),
            key=lambda candidate: (len(candidate), "@" in candidate, candidate),
        )
        if candidates:
            return CodeResolution(code=candidates[0], isin=code)
        if code in self._known_isins:
            return CodeResolution(code=code, isin=code, isin_only=True)
        return CodeResolution(code=None, isin=None)


class LocalAssets:
    """Case-insensitive lookup of local assets by secid and ISIN."""

    def __init__(self, session: Session) -> None:
        self.by_id: dict[int, Asset] = {}
        self._by_secid: dict[str, list[Asset]] = defaultdict(list)
        self._by_isin: dict[str, list[Asset]] = defaultdict(list)
        for asset in session.scalars(select(Asset).order_by(Asset.id)):
            self.by_id[asset.id] = asset
            self._by_secid[asset.secid.strip().upper()].append(asset)
            if asset.isin:
                self._by_isin[asset.isin.strip().upper()].append(asset)

    def find(self, code: str, board: str | None, isin: str | None) -> Asset | None:
        normalized = code.strip().upper()
        candidates = list(self._by_secid.get(normalized, ()))
        if isin:
            candidates.extend(self._by_isin.get(isin.strip().upper(), ()))
        normalized_board = (board or "").strip().upper()
        for asset in candidates:
            if asset.board == normalized_board:
                return asset
        return candidates[0] if candidates else None

    def for_isin(self, isin: str) -> list[Asset]:
        return list(self._by_isin.get(isin.strip().upper(), ()))

    def for_secid(self, code: str) -> list[Asset]:
        return list(self._by_secid.get(code.strip().upper(), ()))


class AssetResolver:
    """Resolve a broker code through manual mapping, alias, local assets and board support.

    A manual ``asset_map`` (``code -> asset_id``) wins over aliases: it is how
    stage 3/4 applies a user's mapping for an ``UNRESOLVED`` code and how a
    previously saved alias can be overridden. Codes are matched
    case-insensitively for both the resolved ticker and the raw report code.
    """

    def __init__(
        self,
        session: Session,
        broker_key: str,
        assets: LocalAssets,
        *,
        asset_map: Mapping[str, int] | None = None,
    ) -> None:
        self._assets = assets
        rows = session.scalars(
            select(BrokerAssetAlias).where(BrokerAssetAlias.broker == broker_key)
        )
        self._alias_asset_ids = {row.code.strip().upper(): row.asset_id for row in rows}
        self._asset_map = {
            code.strip().upper(): asset_id for code, asset_id in (asset_map or {}).items()
        }

    def resolve_manual(self, code: str) -> tuple[int | None, AssetResolution | None]:
        """Resolve only a manual map or a stored alias.

        Used when 3.1/4.1 cannot map an ISIN-like code to a ticker: a user may
        still map that raw code explicitly, and the saved alias must keep
        working on later reports. No board-based ``WILL_CREATE`` decision is
        made here, because an unknown ISIN is not a valid MOEX ``secid``.
        """

        normalized = code.strip().upper()
        mapped_asset_id = self._asset_map.get(normalized) or self._asset_map.get(
            alias_code(normalized)
        )
        if mapped_asset_id is not None and mapped_asset_id in self._assets.by_id:
            return mapped_asset_id, AssetResolution.EXISTING
        alias_asset_id = self._alias_asset_ids.get(alias_code(normalized))
        if alias_asset_id is not None and alias_asset_id in self._assets.by_id:
            return alias_asset_id, AssetResolution.ALIAS
        return None, None

    def resolve_adjustment(
        self,
        code: str,
        isin: str | None,
        asset_type_hint: AssetType | None,
    ) -> tuple[int | None, AssetResolution]:
        """Resolve a 3.1 code without relying on a deal board."""

        asset_id, resolution = self.resolve_manual(code)
        if resolution is not None:
            return asset_id, resolution
        asset = self._assets.find(code, None, isin)
        if asset is not None:
            return asset.id, AssetResolution.EXISTING
        if asset_type_hint is not None:
            return None, AssetResolution.WILL_CREATE
        return None, AssetResolution.UNRESOLVED

    def resolve(
        self,
        code: str,
        board: str | None,
        isin: str | None,
        *,
        raw_code: str | None = None,
        asset_type_hint: AssetType | None = None,
    ) -> tuple[int | None, AssetResolution]:
        for mapped_code in (code, raw_code):
            if not mapped_code:
                continue
            normalized = mapped_code.strip().upper()
            mapped_asset_id = self._asset_map.get(normalized) or self._asset_map.get(
                alias_code(normalized)
            )
            if mapped_asset_id is not None:
                if mapped_asset_id in self._assets.by_id:
                    return mapped_asset_id, AssetResolution.EXISTING
                return None, AssetResolution.UNRESOLVED

        for report_code in (code, raw_code):
            if not report_code:
                continue
            alias_asset_id = self._alias_asset_ids.get(alias_code(report_code))
            if alias_asset_id is not None and alias_asset_id in self._assets.by_id:
                return alias_asset_id, AssetResolution.ALIAS

        asset = self._assets.find(code, board, isin)
        if asset is not None:
            return asset.id, AssetResolution.EXISTING

        normalized_board = (board or "").strip().upper()
        if normalized_board in _SUPPORTED_BOARDS or asset_type_hint is not None:
            return None, AssetResolution.WILL_CREATE
        return None, AssetResolution.UNSUPPORTED


@dataclass(slots=True)
class DealPlan:
    """Internal per-deal state shared by the deal, asset and chain views."""

    deal: ParsedDeal
    code: str
    isin: str | None
    external_id: str
    status: DealStatus
    reason: str | None
    asset_id: int | None
    resolution: AssetResolution | None
    issues: list[BrokerImportIssue]
    chain_net: bool

    @property
    def signed_quantity(self) -> int:
        return self.deal.quantity if self.deal.side is OperationType.BUY else -self.deal.quantity

    @property
    def importable(self) -> bool:
        return self.status is DealStatus.IMPORT


class DealPlanner:
    """Classify every parsed deal without writing anything."""

    def __init__(
        self,
        session: Session,
        report: ParsedReport,
        *,
        broker_key: str,
        identifiers: ReportIdentifiers,
        assets: LocalAssets,
        resolver: AssetResolver,
    ) -> None:
        self._session = session
        self._report = report
        self._broker_key = broker_key
        self._identifiers = identifiers
        self._assets = assets
        self._resolver = resolver
        self._db_external_ids = self._load_db_external_ids()

    def plan_all(self) -> list[DealPlan]:
        seen_trade_numbers: set[str] = set()
        return [self._plan_deal(deal, seen_trade_numbers) for deal in self._report.deals]

    def _plan_deal(self, deal: ParsedDeal, seen: set[str]) -> DealPlan:
        issues: list[BrokerImportIssue] = []
        external_id = external_id_for(self._broker_key, deal)
        duplicate_in_file = deal.trade_number in seen
        seen.add(deal.trade_number)

        resolved = self._identifiers.resolve(deal.code)
        resolved_isin = resolved.isin or (
            deal.code.strip().upper() if _ISIN_PATTERN.match(deal.code.strip().upper()) else None
        )
        fund = (deal.board or "").strip().upper() in _FUND_BOARDS or self._identifiers.is_fund(
            deal.code, resolved_isin, deal.asset_name
        )
        type_hint = self._identifiers.asset_type_hint(deal.code, resolved_isin)
        resolution: AssetResolution | None = None
        asset_id: int | None = None
        asset_type = type_hint
        if resolved.code is None:
            asset_id, resolution = self._resolver.resolve_manual(deal.code)
            if resolution is None and type_hint is not None:
                resolution = AssetResolution.WILL_CREATE
            elif resolution is None:
                resolution = AssetResolution.UNRESOLVED
                issues.append(
                    BrokerImportIssue(
                        severity="error",
                        code=PreviewIssueCode.ASSET_UNRESOLVED,
                        section=Section.DEALS.value,
                        row_number=deal.row_number,
                        message=f"Код {deal.code} не удалось сопоставить с активом",
                        details={"code": deal.code},
                    )
                )
        else:
            asset_id, resolution = self._resolver.resolve(
                resolved.code,
                deal.board,
                resolved_isin,
                raw_code=deal.code,
                asset_type_hint=type_hint,
            )
            local_asset = self._assets.by_id.get(asset_id) if asset_id is not None else None
            if local_asset is not None:
                asset_type = local_asset.type
            if resolved.isin_only:
                issues.append(
                    BrokerImportIssue(
                        severity="warning",
                        code=PreviewIssueCode.ASSET_IDENTIFIED_BY_ISIN,
                        section=Section.DEALS.value,
                        row_number=deal.row_number,
                        message=f"Актив {resolved.code} известен только по ISIN",
                        details={"code": resolved.code},
                    )
                )

        status = DealStatus.IMPORT
        reason: str | None = None
        if duplicate_in_file:
            status = DealStatus.ERROR
            reason = "Сделка с этим номером уже встречалась в файле"
            issues.append(
                BrokerImportIssue(
                    severity="error",
                    code=PreviewIssueCode.DUPLICATE_IN_FILE,
                    section=Section.DEALS.value,
                    row_number=deal.row_number,
                    message=f"Дублирующийся номер сделки {deal.trade_number}",
                    details={"trade_number": deal.trade_number},
                )
            )
        else:
            skip_reason = self._skip_reason(deal, fund=fund)
            if skip_reason is not None:
                status = DealStatus.SKIPPED
                reason = skip_reason
                if fund:
                    resolution = AssetResolution.UNSUPPORTED
                issues.append(
                    BrokerImportIssue(
                        severity="warning",
                        code=PreviewIssueCode.DEAL_SKIPPED,
                        section=Section.DEALS.value,
                        row_number=deal.row_number,
                        message=skip_reason,
                        details={
                            "board": deal.board,
                            "venue": deal.venue,
                            "settlement_type": deal.settlement_type,
                            "settlement_currency": deal.settlement_currency,
                        },
                    )
                )
            elif not self._price_type_supported(deal, asset_type):
                status = DealStatus.ERROR
                reason = f"Для площадки {deal.board} недопустимая валюта цены {deal.price_currency}"
                issues.append(
                    BrokerImportIssue(
                        severity="error",
                        code=PreviewIssueCode.PRICE_TYPE_UNSUPPORTED,
                        section=Section.DEALS.value,
                        row_number=deal.row_number,
                        message=reason,
                        details={
                            "board": deal.board,
                            "price_currency": deal.price_currency.value,
                        },
                    )
                )
            elif resolution in (AssetResolution.UNRESOLVED, AssetResolution.UNSUPPORTED):
                status = DealStatus.ERROR
                resolution = AssetResolution.UNRESOLVED
                reason = f"Код {deal.code} не удалось сопоставить с активом"
            elif external_id in self._db_external_ids:
                status = DealStatus.DUPLICATE
                reason = "Сделка уже импортирована"

        if (
            not fund
            and status in (DealStatus.IMPORT, DealStatus.DUPLICATE)
            and not is_supported_board(deal.board)
        ):
            issues.append(
                BrokerImportIssue(
                    severity="warning",
                    code=PreviewIssueCode.VENUE_MAPPED,
                    section=Section.DEALS.value,
                    row_number=deal.row_number,
                    message=(
                        f"Сделка с площадки {deal.board or deal.venue or '—'} учтена "
                        "как обычная: площадка определяется по активу/MOEX"
                    ),
                    details={
                        "board": deal.board,
                        "venue": deal.venue,
                        "settlement_type": deal.settlement_type,
                    },
                )
            )

        if status is DealStatus.SKIPPED and resolution is None:
            resolution = AssetResolution.UNSUPPORTED

        return DealPlan(
            deal=deal,
            code=resolved.code if resolved.code is not None else deal.code.strip().upper(),
            isin=resolved.isin,
            external_id=external_id,
            status=status,
            reason=reason,
            asset_id=asset_id,
            resolution=resolution,
            issues=issues,
            chain_net=status in (DealStatus.IMPORT, DealStatus.DUPLICATE),
        )

    def _load_db_external_ids(self) -> set[str]:
        external_ids = {
            external_id_for(self._broker_key, deal)
            for deal in self._report.deals
            if deal.trade_number.strip()
        }
        found: set[str] = set()
        ordered = sorted(external_ids)
        for start in range(0, len(ordered), _EXTERNAL_ID_CHUNK):
            chunk = ordered[start : start + _EXTERNAL_ID_CHUNK]
            found.update(
                external_id
                for external_id in self._session.scalars(
                    select(Operation.external_id).where(Operation.external_id.in_(chunk))
                )
                if external_id is not None
            )
        return found

    def attach_manual_duplicate_warnings(self, plans: list[DealPlan]) -> None:
        """Flag manual operations that match a deal but have no external id."""

        asset_ids = sorted({plan.asset_id for plan in plans if plan.asset_id is not None})
        if not asset_ids:
            return

        operations = self._session.scalars(
            select(Operation).where(
                Operation.asset_id.in_(asset_ids),
                Operation.source == OperationSource.MANUAL,
                Operation.external_id.is_(None),
                Operation.trade_date >= self._report.period_from,
                Operation.trade_date <= self._report.period_to,
            )
        )
        by_key: dict[tuple[int, object, OperationType, int, int], Operation] = {}
        for operation in operations:
            key = (
                operation.asset_id,
                operation.trade_date,
                operation.type,
                operation.quantity,
                operation.input_price_micro,
            )
            by_key.setdefault(key, operation)

        for plan in plans:
            if plan.status is not DealStatus.IMPORT or plan.asset_id is None:
                continue
            key = (
                plan.asset_id,
                plan.deal.trade_date,
                plan.deal.side,
                plan.deal.quantity,
                rubles_to_micro(plan.deal.price),
            )
            operation = by_key.get(key)
            if operation is None:
                continue
            plan.issues.append(
                BrokerImportIssue(
                    severity="warning",
                    code=PreviewIssueCode.MANUAL_DUPLICATE,
                    section=Section.DEALS.value,
                    row_number=plan.deal.row_number,
                    message=(
                        "Похожая ручная операция уже есть в портфеле; "
                        "импорт продолжится, проверьте дубль"
                    ),
                    details={"operation_id": operation.id},
                )
            )

    @staticmethod
    def _skip_reason(deal: ParsedDeal, *, fund: bool) -> str | None:
        board = (deal.board or "").strip().upper()
        currency = (deal.settlement_currency or "").strip().upper()

        if fund or board in _FUND_BOARDS:
            return "Фонды/ПИФ/ETF не поддерживаются: сделка пропущена"
        if currency and currency != "RUB":
            return f"Валюта расчётов {currency} не поддерживается: сделка пропущена"
        return None

    @staticmethod
    def _price_type_supported(deal: ParsedDeal, asset_type: AssetType | None) -> bool:
        board = (deal.board or "").strip().upper()
        allowed = _PRICE_TYPES_BY_BOARD.get(board)
        if allowed is not None:
            return deal.price_currency in allowed
        if deal.price_currency is PriceType.PERCENT:
            return asset_type is not AssetType.STOCK
        return True
