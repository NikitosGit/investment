"""Ownership keys and PAID/EXPECTED overlap rules for dividends.

A manual expected dividend is identified by a year in its ``external_id``. The
same year is used to keep a forecast and an actual payment of one asset from
being counted twice. Actual payments do not have a stable external key, so
their year comes from the registry date and falls back to the pay date.
"""

from collections.abc import Collection

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.enums import DataSource, IncomeKind, IncomeStatus
from app.db.models.income import Income

EXPECTED_DIVIDEND_EXTERNAL_ID_PREFIX = "manual:expected-dividend:"


def expected_dividend_external_id(asset_id: int, year: int) -> str:
    """Return the idempotency key of a manual expected dividend."""

    return f"{EXPECTED_DIVIDEND_EXTERNAL_ID_PREFIX}{asset_id}:{year}"


def expected_dividend_key_year(income: Income) -> int | None:
    """Return the year encoded in a manual expected dividend key, if any."""

    external_id = income.external_id
    if external_id is None or not external_id.startswith(EXPECTED_DIVIDEND_EXTERNAL_ID_PREFIX):
        return None
    suffix = external_id.removeprefix(EXPECTED_DIVIDEND_EXTERNAL_ID_PREFIX)
    try:
        asset_id, year = suffix.split(":", 1)
        int(asset_id)
        return int(year)
    except ValueError:
        return None


def dividend_years(income: Income) -> set[int]:
    """Return every year a dividend may be attributed to.

    Both the registry close date and the pay date are considered because a
    payment in January may belong to a registry close in December of the
    previous year. A manual expected dividend additionally carries its year in
    ``external_id``.
    """

    years = {income.pay_date.year}
    if income.record_date is not None:
        years.add(income.record_date.year)
    key_year = expected_dividend_key_year(income)
    if key_year is not None:
        years.add(key_year)
    return years


def remove_expected_dividends(
    session: Session,
    *,
    asset_id: int,
    years: Collection[int] | int,
    keep_id: int | None = None,
) -> int:
    """Delete manual expected dividends of an asset matching ``years``.

    Returns the number of deleted rows. The caller owns the transaction.
    """

    target_years = {years} if isinstance(years, int) else set(years)
    if not target_years:
        return 0

    rows = list(
        session.scalars(
            select(Income).where(
                Income.asset_id == asset_id,
                Income.kind == IncomeKind.DIVIDEND,
                Income.status == IncomeStatus.EXPECTED,
                Income.source == DataSource.MANUAL,
            )
        )
    )
    removed = 0
    for row in rows:
        if keep_id is not None and row.id == keep_id:
            continue
        if dividend_years(row) & target_years:
            session.delete(row)
            removed += 1
    return removed
