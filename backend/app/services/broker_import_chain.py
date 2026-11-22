"""Opening/closing reconciliation for the broker import preview (plan §7).

Positions are aggregated by ISIN, so renames such as ``TMOS -> TMOS@`` do not
create fake discrepancies. Each report row is also verified against the 3.1
identity ``incoming + credited - debited == outgoing``; the ``credited`` and
``debited`` movements that are not explained by imported deals become the
``non_deal_net`` used to detect corporate actions.

The reconciler mutates only the in-memory deal plans (an oversold sale becomes
``ERROR``) and never writes to the database.
"""

import re
from dataclasses import dataclass, field
from datetime import time, timedelta

from sqlalchemy.orm import Session

from app.core.errors import AppError
from app.providers.broker import ParsedBalance, ParsedReport, Section
from app.services import position_service
from app.services.broker_import_models import (
    BrokerChainRow,
    BrokerImportIssue,
    ChainStatus,
    DealStatus,
    PreviewIssueCode,
    Severity,
    broker_key,
    external_id_for,
)
from app.services.broker_import_resolver import (
    DealPlan,
    LocalAssets,
    ReportIdentifiers,
    is_fund,
)

__all__ = ["ChainReconciler"]

_ISIN_PATTERN = re.compile(r"^[A-Z]{2}[A-Z0-9]{9}[0-9]$")


@dataclass(slots=True)
class _ChainBucket:
    """Reconciliation accumulators of one ISIN (or one bare code)."""

    isin: str | None
    code: str
    name: str
    incoming: int = 0
    credited: int = 0
    debited: int = 0
    outgoing: int = 0
    has_balance: bool = False
    has_deals: bool = False
    identity_broken: bool = False
    is_fund: bool = False
    deals_net: int = 0
    skipped_net: int = 0
    has_skipped: bool = False
    codes: set[str] = field(default_factory=set)
    deals: list[DealPlan] = field(default_factory=list)

    @property
    def report_closing(self) -> int:
        return self.outgoing

    @property
    def non_deal_net(self) -> int:
        return (self.credited - self.debited) - self.deals_net


class ChainReconciler:
    """Build chain rows and mark deal-level oversells (read-only)."""

    def __init__(
        self,
        session: Session,
        report: ParsedReport,
        *,
        identifiers: ReportIdentifiers,
        assets: LocalAssets,
    ) -> None:
        self._session = session
        self._report = report
        self._identifiers = identifiers
        self._assets = assets
        self.issues: list[BrokerImportIssue] = []
        self._asset_positions: dict[int, int] = {}
        key = broker_key(report)
        self._report_external_ids = {external_id_for(key, deal) for deal in report.deals}
        self._report_adjustment_prefix = f"broker:adjust:{key}:{report.period_to.isoformat()}:"

    def build(self, plans: list[DealPlan]) -> list[BrokerChainRow]:
        buckets: dict[str, _ChainBucket] = {}
        for balance in self._report.balances:
            self._accumulate_balance(buckets, balance)
        for plan in plans:
            self._accumulate_deal(buckets, plan)

        rows = [self._reconcile(bucket) for bucket in buckets.values()]
        rows.sort(key=lambda row: (row.isin or "", row.code))
        return rows

    # ------------------------------------------------------------- balances

    def _accumulate_balance(self, buckets: dict[str, _ChainBucket], balance: ParsedBalance) -> None:
        code = balance.code.strip().upper()
        isin = (balance.isin or "").strip().upper()
        if not isin and code:
            isin = self._identifiers.isin_for(code) or ""
        if not isin and not code:
            return

        bucket = self._bucket_for(buckets, isin, code, balance.name)
        bucket.has_balance = True
        bucket.is_fund = bucket.is_fund or self._identifiers.is_fund(
            code, isin or None, balance.name
        )
        bucket.incoming += balance.incoming
        bucket.credited += balance.credited
        bucket.debited += balance.debited
        bucket.outgoing += balance.outgoing
        bucket.codes.add(code or isin)

        expected_outgoing = balance.incoming + balance.credited - balance.debited
        if expected_outgoing != balance.outgoing:
            bucket.identity_broken = True
            self.issues.append(
                BrokerImportIssue(
                    severity="error",
                    code=PreviewIssueCode.BALANCE_INCONSISTENT,
                    section=Section.BALANCES.value,
                    row_number=balance.row_number,
                    message=(
                        f"Движение по {code or isin} не сходится: "
                        f"{balance.incoming} + {balance.credited} - "
                        f"{balance.debited} != {balance.outgoing}"
                    ),
                    details={
                        "code": code,
                        "isin": isin or None,
                        "incoming": balance.incoming,
                        "credited": balance.credited,
                        "debited": balance.debited,
                        "outgoing": balance.outgoing,
                    },
                )
            )

        if not isin:
            self.issues.append(
                BrokerImportIssue(
                    severity="warning",
                    code=PreviewIssueCode.CHAIN_ISIN_MISSING,
                    section=Section.BALANCES.value,
                    row_number=balance.row_number,
                    message=f"У строки остатка {code} нет ISIN: сверка выполняется по коду",
                    details={"code": code},
                )
            )

    def _accumulate_deal(self, buckets: dict[str, _ChainBucket], plan: DealPlan) -> None:
        bucket = self._bucket_for(buckets, plan.isin or "", plan.code, plan.deal.asset_name)
        bucket.codes.add(plan.code)
        bucket.has_deals = True
        bucket.is_fund = bucket.is_fund or is_fund(plan.deal.board)

        if plan.chain_net:
            bucket.deals_net += plan.signed_quantity
            bucket.deals.append(plan)
        elif plan.status is DealStatus.SKIPPED:
            bucket.skipped_net += plan.signed_quantity
            bucket.has_skipped = True

    def _bucket_for(
        self, buckets: dict[str, _ChainBucket], isin: str, code: str, name: str
    ) -> _ChainBucket:
        key = f"isin:{isin}" if isin else f"code:{code}"
        bucket = buckets.get(key)
        if bucket is None:
            bucket = _ChainBucket(isin=isin or None, code=code, name=name)
            buckets[key] = bucket
        elif not bucket.name and name:
            bucket.name = name
        if isin and (not bucket.code or _ISIN_PATTERN.match(bucket.code)):
            bucket.code = code or isin
        return bucket

    # --------------------------------------------------------------- verdict

    def _reconcile(self, bucket: _ChainBucket) -> BrokerChainRow:
        opening_db, replay_issues = self._opening_db(bucket)
        self.issues.extend(replay_issues)
        computed_closing = opening_db + bucket.deals_net
        # A split/consolidation credited before the deals must be available to
        # a later sale; ADJUST_OUT is applied after the deals.
        pre_adjustment = (
            max(bucket.report_closing - computed_closing, 0)
            if not bucket.is_fund and opening_db == bucket.incoming
            else 0
        )
        first_blocked = self._simulate(bucket, opening_db + pre_adjustment)
        status, severity, reason = self._verdict(
            bucket,
            opening_db=opening_db,
            computed_closing=computed_closing,
            first_blocked=first_blocked,
        )
        return BrokerChainRow(
            isin=bucket.isin,
            code=self._chain_code(bucket),
            name=bucket.name,
            opening_db=opening_db,
            opening_report=bucket.incoming,
            credited=bucket.credited,
            debited=bucket.debited,
            deals_net=bucket.deals_net,
            non_deal_net=bucket.non_deal_net,
            computed_closing=computed_closing,
            report_closing=bucket.report_closing,
            status=status,
            severity=severity,
            reason=reason,
        )

    def _verdict(
        self,
        bucket: _ChainBucket,
        *,
        opening_db: int,
        computed_closing: int,
        first_blocked: DealPlan | None,
    ) -> tuple[ChainStatus, Severity | None, str]:
        if bucket.is_fund:
            return (
                ChainStatus.UNSUPPORTED,
                "warning",
                "Фонд/ПИФ/ETF: импорт не поддерживается, корректировки не создаются",
            )
        if (
            opening_db == 0
            and bucket.incoming > 0
            and bucket.report_closing == 0
            and not bucket.has_deals
        ):
            return (
                ChainStatus.OK,
                "warning",
                (
                    "Закрытая позиция: в отчёте есть входящий остаток, но итоговый 0; "
                    "история бумаги не восстанавливается"
                ),
            )
        # Missing/extra history is diagnosed before an oversell: on an empty
        # database a sale is blocked by the absent incoming balance, not by the
        # report itself.
        if opening_db == 0 and bucket.incoming > 0:
            if bucket.has_skipped and not bucket.deals:
                return (
                    ChainStatus.UNSUPPORTED,
                    "warning",
                    (
                        "Входящий остаток нельзя восстановить: в отчёте есть "
                        "сделки вне импорта (TQTF/РЕПО)"
                    ),
                )
            return (
                ChainStatus.MISSING_IN_DB,
                "error",
                (
                    "В отчёте есть входящий остаток, а в базе его нет: "
                    "загрузите более ранний отчёт цепочки"
                ),
            )
        if opening_db > 0 and bucket.incoming == 0:
            return (
                ChainStatus.EXTRA_IN_DB,
                "error",
                "В базе есть позиция, которой нет во входящем остатке отчёта",
            )
        if opening_db != bucket.incoming:
            return (
                ChainStatus.MISMATCH,
                "error",
                (f"Входящий остаток не совпадает: в базе {opening_db}, в отчёте {bucket.incoming}"),
            )

        if not bucket.has_balance and bucket.deals_net != 0:
            return (
                ChainStatus.MISMATCH,
                "error",
                "В отчёте нет строки 3.1 для актива со сделками",
            )
        if first_blocked is not None:
            return (
                ChainStatus.OVERSOLD,
                "error",
                (
                    f"Продажа {first_blocked.deal.quantity} шт. по {first_blocked.code} "
                    f"({first_blocked.deal.trade_date.isoformat()}, "
                    f"сделка №{first_blocked.deal.trade_number}) уводит позицию в минус"
                ),
            )
        if bucket.identity_broken:
            return (
                ChainStatus.MISMATCH,
                "error",
                "Движения 3.1 не сходятся с исходящим остатком отчёта",
            )

        non_deal_net = bucket.non_deal_net
        if non_deal_net != 0 and bucket.has_skipped and bucket.skipped_net == non_deal_net:
            return (
                ChainStatus.UNSUPPORTED,
                "warning",
                (
                    "Расхождение объясняется пропущенными сделками "
                    f"(TQTF/РЕПО): {bucket.skipped_net:+d} шт."
                ),
            )
        if non_deal_net != 0:
            return (
                ChainStatus.CORPORATE_ACTION,
                "warning",
                (
                    "Движение вне сделок (корпоративное действие или перевод): "
                    f"зачислено {bucket.credited}, списано {bucket.debited}, "
                    f"сделки {bucket.deals_net:+d}"
                ),
            )
        if computed_closing != bucket.report_closing:
            return (
                ChainStatus.MISMATCH,
                "error",
                (
                    f"Исходящий остаток не совпадает: расчёт {computed_closing}, "
                    f"в отчёте {bucket.report_closing}"
                ),
            )
        return ChainStatus.OK, None, "Остатки совпадают"

    # --------------------------------------------------------------- opening

    def _opening_db(self, bucket: _ChainBucket) -> tuple[int, list[BrokerImportIssue]]:
        assets = list(self._assets.for_isin(bucket.isin)) if bucket.isin else []
        if not assets and bucket.code:
            assets = self._assets.for_secid(bucket.code)

        quantity = 0
        issues: list[BrokerImportIssue] = []
        for asset in {asset.id: asset for asset in assets}.values():
            cached = self._asset_positions.get(asset.id)
            if cached is None:
                cached, replay_issue = self._position_before_period(asset.id, asset.secid)
                self._asset_positions[asset.id] = cached
                if replay_issue is not None:
                    issues.append(replay_issue)
            quantity += cached
        return quantity, issues

    def _position_before_period(
        self, asset_id: int, secid: str
    ) -> tuple[int, BrokerImportIssue | None]:
        cutoff = self._report.period_from - timedelta(days=1)
        operations = [
            operation
            for operation in position_service.load_operations(
                self._session, asset_id, on_date=cutoff
            )
            if operation.external_id not in self._report_external_ids
            and not (
                operation.external_id
                and operation.external_id.startswith(self._report_adjustment_prefix)
            )
        ]
        try:
            return position_service.calculate_position(asset_id, operations).quantity, None
        except AppError as error:
            issue = BrokerImportIssue(
                severity="error",
                code=PreviewIssueCode.POSITION_REPLAY_FAILED,
                section=Section.BALANCES.value,
                row_number=None,
                message=(
                    f"Не удалось восстановить позицию {secid} "
                    f"на {cutoff.isoformat()}: {error.message}"
                ),
                details={"asset_id": asset_id},
            )
            return 0, issue

    # ------------------------------------------------------------ simulation

    def _simulate(self, bucket: _ChainBucket, opening_db: int) -> DealPlan | None:
        running = opening_db
        first_blocked: DealPlan | None = None
        for plan in sorted(
            bucket.deals,
            key=lambda item: (
                item.deal.trade_date,
                item.deal.trade_time or time.min,
                item.deal.row_number,
            ),
        ):
            if plan.signed_quantity > 0:
                running += plan.deal.quantity
                continue
            if plan.deal.quantity <= running:
                running -= plan.deal.quantity
                continue

            if first_blocked is None:
                first_blocked = plan
            message = self._blocked_message(bucket, opening_db, running, plan)
            plan.status = DealStatus.ERROR
            plan.reason = message
            plan.issues.append(
                BrokerImportIssue(
                    severity="error",
                    code=PreviewIssueCode.INSUFFICIENT_QUANTITY,
                    section=Section.DEALS.value,
                    row_number=plan.deal.row_number,
                    message=message,
                    details={
                        "trade_number": plan.deal.trade_number,
                        "trade_date": plan.deal.trade_date.isoformat(),
                        "requested": plan.deal.quantity,
                        "available": running,
                    },
                )
            )
        return first_blocked

    @staticmethod
    def _blocked_message(
        bucket: _ChainBucket, opening_db: int, available: int, plan: DealPlan
    ) -> str:
        if bucket.incoming > opening_db:
            return (
                f"Нет входящего остатка в БД: нельзя продать {plan.deal.quantity} "
                f"по {plan.code}, доступно {available}"
            )
        return (
            f"Недостаточно бумаг для продажи: запрошено {plan.deal.quantity}, доступно {available}"
        )

    @staticmethod
    def _chain_code(bucket: _ChainBucket) -> str:
        candidates = sorted(
            (code for code in bucket.codes if code),
            key=lambda code: (_ISIN_PATTERN.match(code) is not None, "@" in code, len(code), code),
        )
        if candidates:
            return candidates[0]
        return bucket.code or bucket.isin or ""
