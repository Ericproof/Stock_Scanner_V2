/**
 * TypeScript domain models and period/group label maps for the whole-market trend scanner.
 * Mirrors the FastAPI payloads defined in `backend/api/schemas/market.py` and `JobStatus`.
 */

import type { VolumeMetrics } from "../../shared/format";

/** Six lookback periods supported by the whole-market trend scanner table and CSV export. */
export const trendPeriods = {
  "1d": "1 天",
  "1w": "1 周",
  "1m": "1 个月",
  "3m": "3 个月",
  "6m": "6 个月",
  "1y": "1 年",
} as const;
export type TrendPeriod = keyof typeof trendPeriods;
export const trendPeriodIds = Object.keys(trendPeriods) as TrendPeriod[];
export type TrendGroup = "confirmed" | "early";
export type MarketLight = "green" | "yellow" | "red";

/** Display labels for the two candidate trend buckets. */
export const trendLabels: Record<TrendGroup, string> = {
  confirmed: "上升趋势",
  early: "接近启动",
};

export interface ScanFilters {
  min_market_cap_usd: number;
  outperform_spy: boolean;
  near_high_enabled: boolean;
}

interface Performance {
  return_pct: number | null;
  rank: number | null;
}

export interface TrendStock extends VolumeMetrics {
  ticker: string;
  group: TrendGroup;
  sector: string;
  industry: string;
  market_cap_usd: number | null;
  performance: Record<TrendPeriod, Performance>;
  rs_score: number | null;
  pending: string[];
  daily_close: number | null;
  ema50: number | null;
  ema200: number | null;
  ema50_gap_pct: number | null;
  ema200_change20_pct: number | null;
  low_52w: number | null;
  high_52w: number | null;
  above_52w_low_pct: number | null;
  below_52w_high_pct: number | null;
  excess_spy_pct: number | null;
}

export interface MarketScanResult {
  as_of: string;
  complete: boolean;
  filters: ScanFilters;
  market_light: MarketLight | null;
  history_covered: number;
  history_requested: number;
  stocks: TrendStock[];
}

export interface ScanJob {
  id: string;
  state: "running" | "complete" | "failed";
  progress: number;
  message: string;
}
