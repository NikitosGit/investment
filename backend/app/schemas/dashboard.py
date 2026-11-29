"""Dashboard API schemas (plan §8.7)."""

from datetime import date
from typing import Self

from app.core.enums import IncomeByYearMode
from app.core.money import format_money
from app.core.periods import DashboardPeriod as DashboardPeriod
from app.schemas.common import ApiModel
from app.schemas.income import IncomeItem
from app.schemas.position import PositionItem
from app.services.dashboard_service import (
    DashboardData,
    DashboardTotals,
    IncomeByYearData,
    IncomeYearPoint,
    SeriesPoint,
)


class DashboardTotalsOut(ApiModel):
    """Portfolio totals shown above the chart."""

    market_value: str
    invested: str
    dividends_paid: str
    coupons_paid: str
    income_paid_total: str
    expected_coupons: str
    expected_dividends: str
    positions_count: int
    assets_count: int

    @classmethod
    def from_totals(cls, totals: DashboardTotals) -> Self:
        return cls(
            market_value=format_money(totals.market_value_kopecks),
            invested=format_money(totals.invested_kopecks),
            dividends_paid=format_money(totals.dividends_paid_kopecks),
            coupons_paid=format_money(totals.coupons_paid_kopecks),
            income_paid_total=format_money(totals.income_paid_total_kopecks),
            expected_coupons=format_money(totals.expected_coupons_kopecks),
            expected_dividends=format_money(totals.expected_dividends_kopecks),
            positions_count=totals.positions_count,
            assets_count=totals.assets_count,
        )


class DashboardSeriesPointOut(ApiModel):
    """One point of the portfolio value chart."""

    date: date
    market_value: str
    invested: str
    is_partial: bool

    @classmethod
    def from_point(cls, point: SeriesPoint) -> Self:
        return cls(
            date=point.date,
            market_value=format_money(point.market_value_kopecks),
            invested=format_money(point.invested_kopecks),
            is_partial=point.is_partial,
        )


class DashboardResponse(ApiModel):
    """Dashboard totals, positions, chart and upcoming coupons.

    The top-level ``is_partial`` is true when at least one chart point falls
    back to the cost basis, i.e. a part of the series is estimated.
    """

    as_of: date
    currency: str
    period: str
    totals: DashboardTotalsOut
    series: list[DashboardSeriesPointOut]
    positions: list[PositionItem]
    upcoming_coupons: list[IncomeItem]
    is_partial: bool

    @classmethod
    def from_data(cls, data: DashboardData) -> Self:
        return cls(
            as_of=data.as_of,
            currency=data.currency,
            period=data.period,
            totals=DashboardTotalsOut.from_totals(data.totals),
            series=[DashboardSeriesPointOut.from_point(point) for point in data.series],
            positions=[PositionItem.from_view(view) for view in data.positions],
            upcoming_coupons=[IncomeItem.from_view(view) for view in data.upcoming_coupons],
            is_partial=any(point.is_partial for point in data.series),
        )


class IncomeByYearPointOut(ApiModel):
    """One year of the stacked income chart."""

    year: int
    dividends: str
    coupons: str
    total: str

    @classmethod
    def from_point(cls, point: IncomeYearPoint) -> Self:
        return cls(
            year=point.year,
            dividends=format_money(point.dividends_kopecks),
            coupons=format_money(point.coupons_kopecks),
            total=format_money(point.total_kopecks),
        )


class IncomeByYearResponse(ApiModel):
    """Income grouped by pay year for the requested mode."""

    mode: IncomeByYearMode
    currency: str
    years: list[IncomeByYearPointOut]

    @classmethod
    def from_data(cls, data: IncomeByYearData) -> Self:
        return cls(
            mode=data.mode,
            currency=data.currency,
            years=[IncomeByYearPointOut.from_point(point) for point in data.years],
        )
