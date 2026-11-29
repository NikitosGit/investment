"""Dividend synchronization from the configured dividend source.

TradeAlmanac (the default source) publishes a dividend history with the
registry close date, the amount per share and, when known, the payment date.
A dividend is considered received once its registry close date has passed. Its
quantity is the replayed portfolio position on that date, not the current
position: a later sale must not reduce a dividend the portfolio was entitled to.
"""

import logging
from dataclasses import dataclass
from datetime import date

from sqlalchemy import and_, or_, select
from sqlalchemy.orm import Session

from app.core.enums import AssetType, DataSource, IncomeKind, IncomeStatus
from app.core.errors import AppError, ErrorCode
from app.core.money import quantity_cost_kopecks
from app.core.time import today_local
from app.db.models.asset import Asset
from app.db.models.income import Income
from app.providers.dividends import DividendInfo, DividendSource
from app.services import portfolio_service, position_service
from app.services.income_overlap import dividend_years, remove_expected_dividends

logger = logging.getLogger(__name__)

GENERIC_SYNC_ERROR = "Внутренняя ошибка обновления дивидендов"


@dataclass(frozen=True, slots=True)
class DividendSyncStats:
    """Result of synchronizing one asset's dividends."""

    updated: int
    total_kopecks: int


@dataclass(frozen=True, slots=True)
class DividendSyncError:
    """One asset that failed during a batch dividend synchronization."""

    asset_id: int
    secid: str
    error: str


@dataclass(frozen=True, slots=True)
class DividendSyncResult:
    """Summary of a batch dividend synchronization."""

    assets: int
    updated: int
    failed: int
    total_kopecks: int
    errors: list[DividendSyncError]


def sync_dividends(session: Session, client: DividendSource, asset: Asset) -> DividendSyncStats:
    """Synchronize paid dividends of one stock from the configured source.

    The caller owns the transaction: this function never commits or rolls
    back. Only dividends whose registry close date is not in the future are
    stored, and only when the replayed position on that date is positive.
    Existing source rows are recalculated so a corrected operation history or
    a changed dividend amount is reflected on the next synchronization. Manual
    dividends for the same registry date are never overwritten or duplicated.
    A manual expected dividend of the same asset and year is removed so the
    actual payment is not counted twice.
    """

    if asset.type is not AssetType.STOCK:
        return DividendSyncStats(updated=0, total_kopecks=0)

    dividends = client.get_dividends(asset.secid)
    portfolio = portfolio_service.ensure_default_portfolio(session, commit=False)
    today = today_local()
    updated = 0
    total_kopecks = 0

    for dividend in dividends:
        if dividend.currency != "RUB" or dividend.record_date > today:
            continue

        quantity = quantity_on(session, asset.id, dividend.record_date)
        income = _find_source_dividend(session, asset.secid, dividend.record_date)
        if quantity <= 0:
            # A corrected operation history may remove the entitlement. The
            # MOEX row is derived data, so it must not keep a stale amount.
            if income is not None and income.source is DataSource.MOEX:
                session.delete(income)
            continue

        if income is None:
            if _has_manual_dividend(session, asset.id, dividend.record_date):
                remove_expected_dividends(
                    session, asset_id=asset.id, years=dividend.record_date.year
                )
                continue
            income = Income(
                portfolio_id=portfolio.id,
                asset_id=asset.id,
                kind=IncomeKind.DIVIDEND,
                status=IncomeStatus.PAID,
                source=DataSource.MOEX,
                external_id=_external_id(asset.secid, dividend.record_date),
            )
            session.add(income)

        _apply_dividend(income, asset, dividend, quantity)
        remove_expected_dividends(session, asset_id=asset.id, years=dividend_years(income))
        updated += 1
        total_kopecks += quantity_cost_kopecks(quantity, dividend.amount_per_unit_micro)

    session.flush()
    return DividendSyncStats(updated=updated, total_kopecks=total_kopecks)


def sync_all_dividends(
    session: Session,
    client: DividendSource,
    *,
    asset_id: int | None = None,
) -> DividendSyncResult:
    """Synchronize dividends of every active stock (or of one asset).

    Each asset is committed independently. A MOEX failure is collected in
    ``errors`` and does not stop the remaining assets, matching the quote
    refresh contract.
    """

    statement = select(Asset).where(Asset.type == AssetType.STOCK)
    if asset_id is None:
        statement = statement.where(Asset.is_active.is_(True))
    else:
        statement = statement.where(Asset.id == asset_id)
    assets = list(session.scalars(statement.order_by(Asset.id)))

    if asset_id is not None and not assets:
        _ensure_known_stock(session, asset_id)

    updated = 0
    failed = 0
    total_kopecks = 0
    errors: list[DividendSyncError] = []

    for asset in assets:
        asset_id_value, secid = asset.id, asset.secid
        try:
            stats = sync_dividends(session, client, asset)
            session.commit()
            updated += stats.updated
            total_kopecks += stats.total_kopecks
        except Exception as exc:
            session.rollback()
            failed += 1
            errors.append(
                DividendSyncError(
                    asset_id=asset_id_value,
                    secid=secid,
                    error=_error_message(exc),
                )
            )
            if isinstance(exc, AppError):
                logger.warning("Dividend sync failed for %s: %s", secid, exc.message)
            else:
                logger.exception("Dividend sync failed for %s", secid)

    return DividendSyncResult(
        assets=len(assets),
        updated=updated,
        failed=failed,
        total_kopecks=total_kopecks,
        errors=errors,
    )


def quantity_on(session: Session, asset_id: int, on_date: date) -> int:
    """Return the replayed position quantity of an asset on a date."""

    operations = position_service.load_operations(session, asset_id, on_date=on_date)
    return position_service.calculate_position(asset_id, operations).quantity


def _apply_dividend(
    income: Income,
    asset: Asset,
    dividend: DividendInfo,
    quantity: int,
) -> None:
    income.asset_id = asset.id
    income.kind = IncomeKind.DIVIDEND
    income.status = IncomeStatus.PAID
    income.amount_per_unit_micro = dividend.amount_per_unit_micro
    income.quantity = quantity
    income.amount_total_kopecks = quantity_cost_kopecks(quantity, dividend.amount_per_unit_micro)
    income.currency = "RUB"
    income.record_date = dividend.record_date
    # Some sources do not expose the payment date. The registry close date is
    # then the only reliable date and keeps the income timeline meaningful.
    income.pay_date = dividend.payment_date or dividend.record_date
    income.source = DataSource.MOEX
    income.external_id = _external_id(asset.secid, dividend.record_date)


def _external_id(secid: str, record_date: date) -> str:
    return f"tradealmanac:dividend:{secid}:{record_date.isoformat()}"


def _find_source_dividend(session: Session, secid: str, record_date: date) -> Income | None:
    return session.scalar(
        select(Income).where(Income.external_id == _external_id(secid, record_date))
    )


def _has_manual_dividend(session: Session, asset_id: int, record_date: date) -> bool:
    found = session.scalar(
        select(Income.id)
        .where(
            Income.asset_id == asset_id,
            Income.kind == IncomeKind.DIVIDEND,
            Income.status == IncomeStatus.PAID,
            Income.source == DataSource.MANUAL,
            or_(
                Income.record_date == record_date,
                and_(Income.record_date.is_(None), Income.pay_date == record_date),
            ),
        )
        .limit(1)
    )
    return found is not None


def _ensure_known_stock(session: Session, asset_id: int) -> None:
    asset = session.get(Asset, asset_id)
    if asset is None:
        raise AppError(
            ErrorCode.ASSET_NOT_FOUND,
            f"Актив {asset_id} не найден",
            status_code=404,
            details={"asset_id": asset_id},
        )
    raise AppError(
        ErrorCode.BAD_REQUEST,
        "Дивиденды MOEX доступны только для акций",
        status_code=400,
        details={"asset_id": asset_id, "type": asset.type.value},
    )


def _error_message(exc: Exception) -> str:
    if isinstance(exc, AppError):
        return exc.message
    logger.debug("Unexpected dividend sync error", exc_info=exc)
    return GENERIC_SYNC_ERROR
