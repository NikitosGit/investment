"""Bond schedule persistence and face-value calculations.

Coupons and amortizations fetched from MOEX are upserted by a stable
``external_id`` so repeated synchronizations stay idempotent. Paid coupons are
never overwritten by a synchronization.
"""

from collections.abc import Sequence
from datetime import date

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.enums import AssetType, DataSource, IncomeKind, IncomeStatus
from app.core.time import today_local
from app.db.models.asset import Asset
from app.db.models.bond import BondAmortization
from app.db.models.income import Income
from app.providers.moex.schemas import Bondization


def _amortization_external_id(secid: str, amortization_date: date) -> str:
    return f"moex:amortization:{secid}:{amortization_date.isoformat()}"


def _coupon_external_id(secid: str, pay_date: date) -> str:
    return f"moex:coupon:{secid}:{pay_date.isoformat()}"


def sync_bondization(
    session: Session,
    asset: Asset,
    bondization: Bondization,
    *,
    portfolio_id: int,
    include_coupons: bool = True,
) -> None:
    """Upsert amortizations and upcoming expected coupons for a bond.

    ``portfolio_id`` is supplied by the caller so synchronization never
    commits (or creates) a portfolio in the middle of a transaction.
    ``include_coupons=False`` keeps ``income`` untouched, which is required by
    the broker import: it only imports deals and must not create coupons.
    """

    _sync_amortizations(session, asset, bondization)
    if include_coupons:
        _sync_coupons(session, asset, bondization, portfolio_id=portfolio_id)
    session.flush()


def _sync_amortizations(session: Session, asset: Asset, bondization: Bondization) -> None:
    for item in bondization.amortizations:
        external_id = _amortization_external_id(asset.secid, item.amortization_date)
        existing = session.scalar(
            select(BondAmortization).where(BondAmortization.external_id == external_id)
        )
        if existing is None:
            session.add(
                BondAmortization(
                    asset_id=asset.id,
                    amortization_date=item.amortization_date,
                    amount_per_unit_kopecks=item.amount_per_unit_kopecks,
                    source=DataSource.MOEX,
                    external_id=external_id,
                )
            )
        else:
            existing.amortization_date = item.amortization_date
            existing.amount_per_unit_kopecks = item.amount_per_unit_kopecks
            existing.source = DataSource.MOEX


def _sync_coupons(
    session: Session, asset: Asset, bondization: Bondization, *, portfolio_id: int
) -> None:
    today = today_local()
    upcoming = [coupon for coupon in bondization.coupons if coupon.pay_date >= today]
    if not upcoming:
        return

    for coupon in upcoming:
        external_id = _coupon_external_id(asset.secid, coupon.pay_date)
        existing = session.scalar(select(Income).where(Income.external_id == external_id))
        if existing is not None and existing.status == IncomeStatus.PAID:
            continue
        if existing is None:
            session.add(
                Income(
                    portfolio_id=portfolio_id,
                    asset_id=asset.id,
                    kind=IncomeKind.COUPON,
                    status=IncomeStatus.EXPECTED,
                    amount_per_unit_micro=coupon.amount_per_unit_micro,
                    currency="RUB",
                    record_date=coupon.record_date,
                    pay_date=coupon.pay_date,
                    source=DataSource.MOEX,
                    external_id=external_id,
                )
            )
        else:
            existing.asset_id = asset.id
            existing.kind = IncomeKind.COUPON
            existing.source = DataSource.MOEX
            existing.amount_per_unit_micro = coupon.amount_per_unit_micro
            existing.record_date = coupon.record_date
            existing.pay_date = coupon.pay_date


def face_value_from_amortized(asset: Asset, amortized_kopecks: int) -> int | None:
    """Return the face value after subtracting amortization, clamped at zero.

    Stocks have no face value and return ``None``. This pure helper is shared
    by the per-date schedule replay and the SQL aggregate path.
    """

    if asset.type is not AssetType.BOND or asset.initial_face_value_kopecks is None:
        return None
    return max(asset.initial_face_value_kopecks - amortized_kopecks, 0)


def face_value_on(
    asset: Asset,
    amortizations: Sequence[BondAmortization],
    on_date: date,
) -> int | None:
    """Return the face value on a date from a preloaded amortization schedule.

    This is a pure helper so callers that already hold the schedule (for
    example the dashboard series) avoid a query per date.
    """

    amortized = sum(
        amortization.amount_per_unit_kopecks
        for amortization in amortizations
        if amortization.amortization_date <= on_date
    )
    return face_value_from_amortized(asset, amortized)


def current_face_value_kopecks(session: Session, asset: Asset, on_date: date) -> int | None:
    """Return the face value on ``on_date`` after amortization, or None for stocks."""

    if asset.type is not AssetType.BOND or asset.initial_face_value_kopecks is None:
        return None

    amortized = session.scalar(
        select(func.coalesce(func.sum(BondAmortization.amount_per_unit_kopecks), 0)).where(
            BondAmortization.asset_id == asset.id,
            BondAmortization.amortization_date <= on_date,
        )
    )
    return face_value_from_amortized(asset, int(amortized or 0))


def list_amortizations(session: Session, asset_id: int) -> list[BondAmortization]:
    """Return the amortization schedule of an asset ordered by date."""

    return list(
        session.scalars(
            select(BondAmortization)
            .where(BondAmortization.asset_id == asset_id)
            .order_by(BondAmortization.amortization_date, BondAmortization.id)
        )
    )
