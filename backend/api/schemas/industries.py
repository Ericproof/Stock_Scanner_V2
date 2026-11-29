"""Pydantic schemas and period enum for the industry and stock leaderboard endpoints."""

from datetime import date
from enum import StrEnum
from typing import Literal

from pydantic import BaseModel

VolumeStatus = Literal["healthy", "warning"]


class Period(StrEnum):
    """Supported lookback periods for the TradingView-based industry leaderboard."""

    DAY = "1d"
    WEEK = "1w"
    MONTH = "1m"
    QUARTER = "3m"
    HALF_YEAR = "6m"


class BenchmarkStatus(StrEnum):
    """Relative performance status compared with the broad market benchmark (SPY)."""

    OUTPERFORM = "outperform"
    UNDERPERFORM = "underperform"
    FLAT = "flat"


class Performance(BaseModel):
    """Return percentage and rank for a single lookback period."""

    return_pct: float | None
    rank: int | None


class BenchmarkedPerformance(Performance):
    """Period performance augmented with excess return and status versus SPY."""

    excess_spy_pct: float | None = None
    vs_spy: BenchmarkStatus | None = None


class StockPerformance(BenchmarkedPerformance):
    """Stock-level period performance including market-wide 1-99 RS score."""

    rs_score: int | None = None


class IndustryPerformance(BenchmarkedPerformance):
    """Industry-level performance including how many stocks had valid data for the period."""

    sample_count: int


class IndustryRow(BaseModel):
    """One ranked industry entry returned by `GET /api/industries`."""

    industry: str
    member_count: int
    performance: dict[Period, IndustryPerformance]


class StockRow(BaseModel):
    """One ranked stock entry returned by `GET /api/industries/{industry}`."""

    ticker: str
    market_cap_usd: float
    performance: dict[Period, StockPerformance]
    volume_ratio: float | None = None
    up_down_volume_ratio: float | None = None
    heavy_down_days_20d: int | None = None
    heavy_down_days_10d: int | None = None
    volume_status: VolumeStatus | None = None


class RankingContext(BaseModel):
    """Shared metadata describing the trading session, active period, SPY benchmark, and universe size."""

    as_of: date
    period: Period
    min_market_cap_usd: int
    ranked_count: int
    spy_return_pct: float | None = None


class IndustryRanking(RankingContext):
    """Top-level response payload for the industry leaderboard."""

    industries: list[IndustryRow]


class StockRanking(RankingContext):
    """Top-level response payload for an individual industry's stock leaderboard."""

    industry: str
    member_count: int
    stocks: list[StockRow]
