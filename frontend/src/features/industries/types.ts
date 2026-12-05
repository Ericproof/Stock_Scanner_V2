/**
 * TypeScript domain models and period metadata for the industry and stock leaderboards.
 * Mirrors the Pydantic response schemas defined in `backend/api/schemas/industries.py`.
 */

import type { VolumeMetrics } from "../../shared/format";

/** Five lookback periods supported by the TradingView-backed industry leaderboard. */
export const periods = [
  { id: "1d", label: "1 天" },
  { id: "1w", label: "1 周" },
  { id: "1m", label: "1 个月" },
  { id: "3m", label: "3 个月" },
  { id: "6m", label: "6 个月" },
] as const;

export type Period = (typeof periods)[number]["id"];

export type BenchmarkStatus = "outperform" | "underperform" | "flat";

export const benchmarkStatusLabels: Record<BenchmarkStatus, string> = {
  outperform: "强",
  underperform: "弱",
  flat: "持平",
};

export const benchmarkStatusTooltips: Record<BenchmarkStatus, string> = {
  outperform: "强于大盘",
  underperform: "弱于大盘",
  flat: "与大盘持平",
};

export interface Performance {
  return_pct: number | null;
  rank: number | null;
  excess_spy_pct: number | null;
  vs_spy: BenchmarkStatus | null;
  rs_score?: number | null;
}

interface IndustryPerformance extends Performance {
  sample_count: number;
}

interface StockPerformance extends Performance {
  rs_score: number | null;
}

export interface IndustryRow {
  industry: string;
  member_count: number;
  performance: Record<Period, IndustryPerformance>;
}

export interface StockRow extends VolumeMetrics {
  ticker: string;
  market_cap_usd: number;
  performance: Record<Period, StockPerformance>;
}

export interface RankingContext {
  as_of: string;
  period: Period;
  min_market_cap_usd: number;
  ranked_count: number;
  spy_return_pct: number | null;
}

export interface IndustryRanking extends RankingContext {
  industries: IndustryRow[];
}

export interface StockRanking extends RankingContext {
  industry: string;
  member_count: number;
  stocks: StockRow[];
}
