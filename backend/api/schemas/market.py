"""Pydantic schemas for the whole-market trend scan request and result payloads."""

from datetime import date
from typing import Literal

from pydantic import BaseModel, Field

from .industries import Performance, VolumeStatus


class ScanFilters(BaseModel):
    """User-configurable screening criteria submitted to `POST /api/market-scan`."""

    min_market_cap_usd: float = Field(default=0, ge=0, allow_inf_nan=False)
    outperform_spy: bool = True
    near_high_enabled: bool = False


class TrendStock(BaseModel):
    """One qualifying uptrend or near-start stock returned to the frontend table and CSV exporter."""

    ticker: str
    group: Literal["confirmed", "early"]
    sector: str
    industry: str
    market_cap_usd: float | None = None
    performance: dict[str, Performance]
    rs_score: int | None = None
    pending: list[str] = Field(default_factory=list)
    daily_close: float | None = None
    ema50: float | None = None
    ema200: float | None = None
    ema50_gap_pct: float | None = None
    ema200_change20_pct: float | None = None
    low_52w: float | None = None
    high_52w: float | None = None
    above_52w_low_pct: float | None = None
    below_52w_high_pct: float | None = None
    excess_spy_pct: float | None = None
    volume_ratio: float | None = None
    up_down_volume_ratio: float | None = None
    heavy_down_days_20d: int | None = None
    heavy_down_days_10d: int | None = None
    volume_status: VolumeStatus | None = None


class MarketScanResult(BaseModel):
    """Persisted whole-market scan snapshot served by `GET /api/market-scan/result`."""

    as_of: date
    complete: bool
    filters: ScanFilters
    market_light: Literal["green", "yellow", "red"] | None
    history_covered: int
    history_requested: int
    stocks: list[TrendStock]
