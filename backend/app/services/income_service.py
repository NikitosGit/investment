"""Dividends and coupons: expected schedules, actual payments and totals.

Monetary inputs of the write functions are expressed in **rubles** as
:class:`~decimal.Decimal` (an ``int`` is treated as whole rubles); the service
converts them to integer kopecks and millionths before touching the database.
Expected coupons are never stored with their computed total: it is derived on
read from the current replayed quantity (plan §6.5). Only actual payments
(``PAID``) persist ``quantity`` and ``amount_total_kopecks`` (plan §6.6).
"""

from collections import Counter
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from datetime import date

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.enums import AssetType, DataSource, IncomeKind, IncomeStatus
from app.core.errors import AppError, ErrorCode
from app.core.money import quantity_cost_kopecks, unit_price_from_total_micro
from app.core.time import today_local
from app.db.models.asset import Asset
from app.db.models.income import Income
from app.providers.moex.client import MoexClient
from app.services import (
    asset_service,
    bondization_service,
    portfolio_service,
    position_service,
)
from app.services.income_overlap import (
    dividend_years,
    expected_dividend_external_id,
    remove_expected_dividends,
)
from app.services.income_rules import (
    UPDATE_FIELDS,
    MoneyInput,
    apply_expected_changes,
    apply_paid_changes,
    ensure_expected_pay_date_year,
    ensure_quantity,
    positive_kopecks,
    positive_micro,
)


@dataclass(frozen=True, slots=True)
class IncomeView:
    """An income record enriched with its asset and computed amounts."""

    income: Income
    asset_secid: str
    quantity: int | None
    amount_total_kopecks: int | None
    is_overdue: bool


@dataclass(frozen=True, slots=True)
class IncomeTotals:
    """Portfolio income totals in kopecks."""

    dividends_paid_kopecks: int
    coupons_paid_kopecks: int
    expected_coupons_kopecks: int
    dividends_expected_kopecks: int


@dataclass(frozen=True, slots=True)
class ExpectedDividendInput:
    """One manually entered expected dividend of a bulk request."""

    asset_id: int
    amount_per_unit: MoneyInput
    pay_date: date | None = None
    record_date: date | None = None
    note: str | None = None


@dataclass(frozen=True, slots=True)
class ExpectedDividendResult:
    """Outcome of a bulk upsert of expected dividends."""

    created: int
    updated: int
    skipped: int
    incomes: list[Income]
    warnings: list[str]


# The API accepts the current year and two planning years ahead.
EXPECTED_DIVIDEND_MAX_YEARS_AHEAD = 2


def list_incomes(
    session: Session,
    *,
    status: IncomeStatus | None = None,
    kind: IncomeKind | None = None,
    asset_id: int | None = None,
    from_date: date | None = None,
    to_date: date | None = None,
) -> list[Income]:
    """Return incomes ordered by pay date, filtering pay dates inclusively."""

    statement = select(Income)
    if status is not None:
        statement = statement.where(Income.status == status)
    if kind is not None:
        statement = statement.where(Income.kind == kind)
    if asset_id is not None:
        statement = statement.where(Income.asset_id == asset_id)
    if from_date is not None:
        statement = statement.where(Income.pay_date >= from_date)
    if to_date is not None:
        statement = statement.where(Income.pay_date <= to_date)
    statement = statement.order_by(Income.pay_date, Income.id)
    return list(session.scalars(statement))


def get_income(session: Session, income_id: int) -> Income:
    """Return an income record or raise a 404 domain error."""

    income = session.get(Income, income_id)
    if income is None:
        raise AppError(
            ErrorCode.NOT_FOUND,
            f"Доход {income_id} не найден",
            status_code=404,
            details={"income_id": income_id},
        )
    return income


def build_views(session: Session, incomes: Sequence[Income]) -> list[IncomeView]:
    """Attach secids and computed amounts to income records.

    Asset secids are loaded in one query and each required position is replayed
    at most once. For ``EXPECTED`` dividends the quantity is taken on the
    registry date when it is known, otherwise from the current position. For
    ``EXPECTED`` coupons and ``PAID`` rows the existing rules apply.
    """

    if not incomes:
        return []

    asset_ids = {income.asset_id for income in incomes}
    secids = dict(
        session.execute(select(Asset.id, Asset.secid).where(Asset.id.in_(asset_ids))).all()
    )
    today = today_local()
    quantities: dict[tuple[int, date | None], int] = {}

    views: list[IncomeView] = []
    for income in incomes:
        if income.status is IncomeStatus.PAID:
            views.append(
                IncomeView(
                    income=income,
                    asset_secid=secids.get(income.asset_id, ""),
                    quantity=income.quantity,
                    amount_total_kopecks=income.amount_total_kopecks,
                    is_overdue=False,
                )
            )
            continue

        on_date = income.record_date if income.kind is IncomeKind.DIVIDEND else None
        cache_key = (income.asset_id, on_date)
        quantity = quantities.get(cache_key)
        if quantity is None:
            quantity = expected_quantity(session, income)
            quantities[cache_key] = quantity
        views.append(
            IncomeView(
                income=income,
                asset_secid=secids.get(income.asset_id, ""),
                quantity=quantity,
                amount_total_kopecks=expected_amount(income, quantity),
                is_overdue=income.pay_date < today,
            )
        )
    return views


def list_income_views(
    session: Session,
    *,
    status: IncomeStatus | None = None,
    kind: IncomeKind | None = None,
    asset_id: int | None = None,
    from_date: date | None = None,
    to_date: date | None = None,
) -> list[IncomeView]:
    """Return filtered incomes together with their computed view data."""

    incomes = list_incomes(
        session,
        status=status,
        kind=kind,
        asset_id=asset_id,
        from_date=from_date,
        to_date=to_date,
    )
    return build_views(session, incomes)


def create_manual(
    session: Session,
    *,
    asset_id: int,
    kind: IncomeKind,
    amount_total: MoneyInput,
    pay_date: date,
    quantity: int | None = None,
    amount_per_unit: MoneyInput | None = None,
    record_date: date | None = None,
    note: str | None = None,
) -> Income:
    """Create an actual (``PAID``) dividend or coupon entered by the user.

    A missing quantity defaults to the current replayed quantity (``0`` is
    allowed and stored as is). The total is authoritative: the per-unit value
    is always derived from the total when the quantity is positive, and stored
    as ``None`` at zero quantity. A supplied per-unit value is validated for
    the request contract but does not change the stored amount. A paid dividend
    replaces a manual forecast of the same asset and year.
    """

    asset = asset_service.get_asset(session, asset_id)
    total_kopecks = positive_kopecks(amount_total, "amount_total")

    if quantity is None:
        quantity = current_quantity(session, asset.id)
    ensure_quantity(quantity)
    if amount_per_unit is not None:
        # The total is authoritative: validate the supplied value, then derive
        # the stored per-unit value from the total (plan §6.6).
        positive_micro(amount_per_unit, "amount_per_unit")
    per_unit_micro = unit_price_from_total_micro(total_kopecks, quantity)

    portfolio = portfolio_service.ensure_default_portfolio(session, commit=False)
    income = Income(
        portfolio_id=portfolio.id,
        asset_id=asset.id,
        kind=kind,
        status=IncomeStatus.PAID,
        amount_per_unit_micro=per_unit_micro,
        quantity=quantity,
        amount_total_kopecks=total_kopecks,
        currency="RUB",
        record_date=record_date,
        pay_date=pay_date,
        source=DataSource.MANUAL,
        external_id=None,
        note=note,
    )
    session.add(income)
    if kind is IncomeKind.DIVIDEND:
        remove_expected_dividends(session, asset_id=asset.id, years=dividend_years(income))
    try:
        session.commit()
    except Exception:
        session.rollback()
        raise
    session.refresh(income)
    return income


def upsert_expected_dividends(
    session: Session,
    *,
    year: int,
    items: Sequence[ExpectedDividendInput],
) -> ExpectedDividendResult:
    """Create or update manual expected dividends of one year atomically.

    Every asset/year pair has one row keyed by ``external_id``. The registry
    date defaults to the pay date and is used to replay the entitled quantity.
    A paid dividend of the asset in the same year takes precedence: an existing
    manual forecast is deleted, no new row is created, and the reason is
    returned as a warning. All structure is validated before the first write;
    any later failure rolls the whole unit of work back.
    """

    if not items:
        raise AppError(
            ErrorCode.BAD_REQUEST,
            "Список ожидаемых дивидендов пуст",
            status_code=400,
            details={"items": 0},
        )

    today = today_local()
    if year < 2000 or year > today.year + EXPECTED_DIVIDEND_MAX_YEARS_AHEAD:
        raise AppError(
            ErrorCode.BAD_REQUEST,
            "Год прогноза вне допустимого диапазона",
            status_code=400,
            details={
                "year": year,
                "min": 2000,
                "max": today.year + EXPECTED_DIVIDEND_MAX_YEARS_AHEAD,
            },
        )

    counts = Counter(item.asset_id for item in items)
    duplicate_ids = sorted(asset_id for asset_id, count in counts.items() if count > 1)
    if duplicate_ids:
        raise AppError(
            ErrorCode.BAD_REQUEST,
            "Актив указан несколько раз в одном запросе",
            status_code=400,
            details={"asset_ids": duplicate_ids},
        )

    asset_ids = {item.asset_id for item in items}
    assets = (
        {asset.id: asset for asset in session.scalars(select(Asset).where(Asset.id.in_(asset_ids)))}
        if asset_ids
        else {}
    )
    missing_ids = sorted(asset_ids - set(assets))
    if missing_ids:
        raise AppError(
            ErrorCode.ASSET_NOT_FOUND,
            f"Актив {missing_ids[0]} не найден",
            status_code=404,
            details={"asset_ids": missing_ids},
        )
    non_stock = sorted(
        asset_id for asset_id, asset in assets.items() if asset.type is not AssetType.STOCK
    )
    if non_stock:
        raise AppError(
            ErrorCode.BAD_REQUEST,
            "Ожидаемые дивиденды доступны только для акций",
            status_code=400,
            details={"asset_ids": non_stock},
        )

    year_end = date(year, 12, 31)
    resolved: list[tuple[ExpectedDividendInput, Asset, date, date, str]] = []
    for item in items:
        if item.pay_date is not None and item.pay_date.year != year:
            raise AppError(
                ErrorCode.BAD_REQUEST,
                "Дата выплаты должна относиться к выбранному году",
                status_code=400,
                details={
                    "asset_id": item.asset_id,
                    "pay_date": item.pay_date.isoformat(),
                    "year": year,
                },
            )
        if item.record_date is not None and item.record_date.year != year:
            raise AppError(
                ErrorCode.BAD_REQUEST,
                "Дата реестра должна относиться к выбранному году",
                status_code=400,
                details={
                    "asset_id": item.asset_id,
                    "record_date": item.record_date.isoformat(),
                    "year": year,
                },
            )
        pay_date = item.pay_date or year_end
        record_date = item.record_date or pay_date
        resolved.append(
            (
                item,
                assets[item.asset_id],
                pay_date,
                record_date,
                expected_dividend_external_id(item.asset_id, year),
            )
        )

    external_ids = {external_id for _item, _asset, _pay_date, _record_date, external_id in resolved}
    paid_years_by_asset: dict[int, set[int]] = {}
    paid_rows = session.scalars(
        select(Income).where(
            Income.asset_id.in_(asset_ids),
            Income.kind == IncomeKind.DIVIDEND,
            Income.status == IncomeStatus.PAID,
        )
    )
    for paid in paid_rows:
        paid_years_by_asset.setdefault(paid.asset_id, set()).update(dividend_years(paid))
    existing_by_external_id = {
        income.external_id: income
        for income in session.scalars(select(Income).where(Income.external_id.in_(external_ids)))
    }

    created = 0
    updated = 0
    skipped = 0
    touched: list[Income] = []
    warnings: list[str] = []
    portfolio = None

    try:
        for item, asset, pay_date, record_date, external_id in resolved:
            if year in paid_years_by_asset.get(asset.id, set()):
                removed = remove_expected_dividends(session, asset_id=asset.id, years=year)
                skipped += 1
                action = "прогноз удалён" if removed else "прогноз не создан"
                warnings.append(f"{asset.secid}: дивиденд за {year} год уже выплачен, {action}")
                continue

            existing = existing_by_external_id.get(external_id)
            if existing is not None:
                if (
                    existing.status is not IncomeStatus.EXPECTED
                    or existing.kind is not IncomeKind.DIVIDEND
                    or existing.source is not DataSource.MANUAL
                ):
                    skipped += 1
                    warnings.append(f"{asset.secid}: существующая запись за {year} год не изменена")
                    continue
                existing.amount_per_unit_micro = positive_micro(
                    item.amount_per_unit, "amount_per_unit"
                )
                if item.pay_date is not None:
                    existing.pay_date = item.pay_date
                if item.record_date is not None:
                    existing.record_date = item.record_date
                if item.note is not None:
                    existing.note = item.note
                updated += 1
                touched.append(existing)
                continue

            if portfolio is None:
                portfolio = portfolio_service.ensure_default_portfolio(session, commit=False)
            income = Income(
                portfolio_id=portfolio.id,
                asset_id=asset.id,
                kind=IncomeKind.DIVIDEND,
                status=IncomeStatus.EXPECTED,
                amount_per_unit_micro=positive_micro(item.amount_per_unit, "amount_per_unit"),
                quantity=None,
                amount_total_kopecks=None,
                currency="RUB",
                record_date=record_date,
                pay_date=pay_date,
                source=DataSource.MANUAL,
                external_id=external_id,
                note=item.note,
            )
            session.add(income)
            created += 1
            touched.append(income)

        session.commit()
    except Exception:
        session.rollback()
        raise

    return ExpectedDividendResult(
        created=created,
        updated=updated,
        skipped=skipped,
        incomes=touched,
        warnings=warnings,
    )


def update_income(session: Session, income_id: int, changes: dict) -> Income:
    """Apply the provided fields to an income record.

    Expected coupons only accept display fields: their amounts are derived from
    the position and their pay date is the key of the MOEX schedule (and of the
    ``external_id`` used for idempotent synchronization). A manual expected
    dividend may change its amount, pay date within the key year, registry date
    and note. Paid rows keep the monetary invariants: a non-negative quantity
    and a non-null total.
    """

    income = get_income(session, income_id)
    unknown = set(changes) - UPDATE_FIELDS
    if unknown:
        raise AppError(
            ErrorCode.BAD_REQUEST,
            f"Нельзя изменить поля: {', '.join(sorted(unknown))}",
            status_code=400,
            details={"fields": sorted(unknown)},
        )

    try:
        if income.status is IncomeStatus.EXPECTED:
            apply_expected_changes(income, changes)
        else:
            apply_paid_changes(income, changes)
        session.commit()
    except Exception:
        session.rollback()
        raise
    session.refresh(income)
    return income


def mark_paid(
    session: Session,
    income_id: int,
    *,
    amount_total: MoneyInput | None = None,
    pay_date: date | None = None,
) -> Income:
    """Confirm an expected income as paid, computing amounts when omitted.

    A dividend is fixed at the replayed position on its registry close date, so
    a sale after the registry does not reduce the payment. A manual expected
    dividend keeps the year of its key: a pay date of another year is rejected.
    Any other manual forecast of the same asset and year is removed.
    """

    income = get_income(session, income_id)
    if income.status is IncomeStatus.PAID:
        raise AppError(
            ErrorCode.INCOME_ALREADY_PAID,
            f"Доход {income_id} уже выплачен",
            status_code=409,
            details={"income_id": income_id},
        )
    if pay_date is not None:
        ensure_expected_pay_date_year(income, pay_date)

    quantity = expected_quantity(session, income)
    if amount_total is not None:
        total_kopecks = positive_kopecks(amount_total, "amount_total")
        per_unit_micro = unit_price_from_total_micro(total_kopecks, quantity)
    elif income.amount_per_unit_micro is None:
        raise AppError(
            ErrorCode.BAD_REQUEST,
            "Не указана сумма дохода",
            status_code=400,
            details={"income_id": income_id},
        )
    else:
        total_kopecks = expected_amount(income, quantity)
        per_unit_micro = income.amount_per_unit_micro

    income.quantity = quantity
    income.amount_total_kopecks = total_kopecks
    income.amount_per_unit_micro = per_unit_micro
    income.pay_date = pay_date or income.pay_date
    income.status = IncomeStatus.PAID
    if income.kind is IncomeKind.DIVIDEND:
        remove_expected_dividends(
            session,
            asset_id=income.asset_id,
            years=dividend_years(income),
            keep_id=income.id,
        )
    try:
        session.commit()
    except Exception:
        session.rollback()
        raise
    session.refresh(income)
    return income


def delete_income(session: Session, income_id: int) -> None:
    """Delete an income record."""

    income = get_income(session, income_id)
    try:
        session.delete(income)
        session.commit()
    except Exception:
        session.rollback()
        raise


def expected_amount(income: Income, current_quantity: int) -> int:
    """Return the expected amount in kopecks for ``current_quantity`` units."""

    if income.amount_per_unit_micro is None:
        return 0
    return quantity_cost_kopecks(current_quantity, income.amount_per_unit_micro)


def expected_quantity(session: Session, income: Income) -> int:
    """Return the quantity an expected income is entitled to.

    An expected dividend uses the replayed position on its registry close date
    when known: a later sale must not reduce the entitlement. Every other
    expected income uses the current position.
    """

    if income.kind is IncomeKind.DIVIDEND and income.record_date is not None:
        return quantity_on(session, income.asset_id, income.record_date)
    return current_quantity(session, income.asset_id)


def iter_expected_amounts(
    session: Session,
    portfolio_id: int,
    *,
    kind: IncomeKind | None = None,
) -> Iterator[tuple[Income, int, int]]:
    """Yield expected rows with their entitled quantity and amount in kopecks.

    A forecast whose asset already has a paid dividend in an overlapping year
    (pay, registry or manual key year) is skipped, so callers never count it
    twice. Quantities are cached per ``(asset_id, record_date)`` pair, which
    keeps a multi-year schedule from replaying the same history for every row.
    An optional ``kind`` narrows both the query and the paid-year map setup.
    """

    paid_years_by_asset: dict[int, set[int]] = {}
    if kind in (None, IncomeKind.DIVIDEND):
        for paid in session.scalars(
            select(Income).where(
                Income.portfolio_id == portfolio_id,
                Income.kind == IncomeKind.DIVIDEND,
                Income.status == IncomeStatus.PAID,
            )
        ):
            paid_years_by_asset.setdefault(paid.asset_id, set()).update(dividend_years(paid))

    statement = select(Income).where(
        Income.portfolio_id == portfolio_id,
        Income.status == IncomeStatus.EXPECTED,
    )
    if kind is not None:
        statement = statement.where(Income.kind == kind)

    quantities: dict[tuple[int, date | None], int] = {}
    for row in session.scalars(statement):
        if row.kind is IncomeKind.DIVIDEND and (
            dividend_years(row) & paid_years_by_asset.get(row.asset_id, set())
        ):
            continue
        cache_key = (row.asset_id, row.record_date if row.kind is IncomeKind.DIVIDEND else None)
        if cache_key not in quantities:
            quantities[cache_key] = expected_quantity(session, row)
        quantity = quantities[cache_key]
        yield row, quantity, expected_amount(row, quantity)


def current_quantity(session: Session, asset_id: int) -> int:
    """Replay the operation history of an asset as of today and return quantity.

    Future-dated operations are excluded: a scheduled trade must not change
    the quantity used for expected coupons before it happens.
    """

    return quantity_on(session, asset_id, today_local())


def quantity_on(session: Session, asset_id: int, on_date: date) -> int:
    """Replay the operation history of an asset on a date and return quantity."""

    operations = position_service.load_operations(session, asset_id, on_date=on_date)
    return position_service.calculate_position(asset_id, operations).quantity


def totals(session: Session, portfolio_id: int = 1) -> IncomeTotals:
    """Return paid and expected income totals of a portfolio.

    Coupons are summed at the current quantity; dividends use the registry
    date when known. Overdue rows stay included because they are still expected
    to be paid. A forecast whose asset/year already has a paid dividend is
    excluded to avoid double counting. An asset with a zero position
    contributes zero.
    """

    dividends_paid = _paid_sum(session, portfolio_id, IncomeKind.DIVIDEND)
    coupons_paid = _paid_sum(session, portfolio_id, IncomeKind.COUPON)
    expected_coupons = _expected_sum(session, portfolio_id, IncomeKind.COUPON)
    expected_dividends = _expected_sum(session, portfolio_id, IncomeKind.DIVIDEND)
    return IncomeTotals(
        dividends_paid_kopecks=dividends_paid,
        coupons_paid_kopecks=coupons_paid,
        expected_coupons_kopecks=expected_coupons,
        dividends_expected_kopecks=expected_dividends,
    )


def _paid_sum(session: Session, portfolio_id: int, kind: IncomeKind) -> int:
    sum_kopecks = session.scalar(
        select(func.coalesce(func.sum(Income.amount_total_kopecks), 0)).where(
            Income.portfolio_id == portfolio_id,
            Income.kind == kind,
            Income.status == IncomeStatus.PAID,
        )
    )
    return int(sum_kopecks or 0)


def _expected_sum(session: Session, portfolio_id: int, kind: IncomeKind) -> int:
    return sum(
        amount_kopecks
        for _row, _quantity, amount_kopecks in iter_expected_amounts(
            session, portfolio_id, kind=kind
        )
    )


def sync_coupons(session: Session, client: MoexClient, asset: Asset) -> int:
    """Synchronize the coupon schedule of a bond and return upcoming coupons.

    The caller owns the transaction: this function never commits or rolls back,
    so a failure and the surrounding unit of work stay under the caller's
    control. The returned count covers the bond's ``EXPECTED`` coupons with a
    pay date on or after today, i.e. the rows the schedule maintains.
    """

    bondization = client.get_bondization(asset.secid)
    portfolio = portfolio_service.ensure_default_portfolio(session, commit=False)
    bondization_service.sync_bondization(session, asset, bondization, portfolio_id=portfolio.id)

    upcoming = session.scalar(
        select(func.count())
        .select_from(Income)
        .where(
            Income.asset_id == asset.id,
            Income.kind == IncomeKind.COUPON,
            Income.status == IncomeStatus.EXPECTED,
            Income.pay_date >= today_local(),
        )
    )
    return int(upcoming or 0)
