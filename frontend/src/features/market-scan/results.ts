/**
 * Client-side ranking, sorting, and CSV export helpers for whole-market scan results.
 * Reads period metrics (with legacy monthly key fallback), sorts stocks by rank with
 * alphabetical ticker tie-breaking, and exports UTF-8 BOM CSV files with spreadsheet
 * formula-injection protection.
 */

import { tradingViewUrl, USD_PER_CAP_UNIT, volumeStatusLabels } from "../../shared/format";
import { translateIndustry, translateSector } from "../../shared/taxonomy";
import { trendLabels, trendPeriodIds, trendPeriods } from "./types";
import type { TrendPeriod, TrendStock } from "./types";

/** Look up a stock's return and rank for `period`, falling back to legacy monthly keys. */
export function stockPerformance(stock: TrendStock, period: TrendPeriod) {
  // A rebuilt frontend can briefly be served by a backend using the old monthly keys.
  const performance: Partial<Record<string, TrendStock["performance"][TrendPeriod]>> = stock.performance;
  return performance[period] ?? performance[period.replace(/m$/, "")] ?? { return_pct: null, rank: null };
}

/** Return stocks that have a valid rank for `period`, ordered by ascending rank then ticker. */
export function sortStocks(stocks: TrendStock[], period: TrendPeriod) {
  // Rank only stocks with data for the selected period. Break ties by ticker.
  return stocks
    .flatMap((stock) => {
      const { rank } = stockPerformance(stock, period);
      return rank === null ? [] : [{ stock, rank }];
    })
    .sort((a, b) => a.rank - b.rank || a.stock.ticker.localeCompare(b.stock.ticker))
    .map(({ stock }) => stock);
}

/** Escape a CSV cell and prefix formula-leading characters (`=`, `+`, `-`, `@`) to prevent injection. */
function csvCell(value: string | number | null) {
  if (value === null) return "";
  if (typeof value === "number") return String(value);
  // Prevent imported industry names from becoming spreadsheet formulas.
  const safe = /^[=+\-@\t\r\n]/.test(value) || /^[=+\-@]/.test(value.trimStart()) ? `'${value}` : value;
  return `"${safe.replaceAll('"', '""')}"`;
}

/** Trigger a browser download of the currently filtered rows as a UTF-8 CSV file. */
export function downloadResult(asOf: string, rows: TrendStock[]) {
  const header = [
    "股票代码", "候选类型", "板块", "行业", "市值（亿美元）",
    ...trendPeriodIds.flatMap((period) => [`${trendPeriods[period]}涨幅 (%)`, `${trendPeriods[period]}排名`]),
    "RS 评分", "超额收益（百分点）", "高于 52 周低点 (%)", "低于 52 周高点 (%)",
    "EMA200 20 日变化 (%)", "EMA50 与 EMA200 差距 (%)", "待确认条件",
    "量比 (%)", "20 日涨跌量比", "近 20 日放量大跌天数", "近 10 日放量大跌天数", "量能状态",
    "收盘价", "EMA50", "EMA200", "52 周低点", "52 周高点", "图表",
  ];
  const body = rows.map((stock) => [
    stock.ticker, trendLabels[stock.group], translateSector(stock.sector), translateIndustry(stock.industry),
    stock.market_cap_usd === null ? null : stock.market_cap_usd / USD_PER_CAP_UNIT,
    ...trendPeriodIds.flatMap((period) => {
      const { return_pct, rank } = stockPerformance(stock, period);
      return [return_pct, rank];
    }),
    stock.rs_score, stock.excess_spy_pct, stock.above_52w_low_pct, stock.below_52w_high_pct,
    stock.ema200_change20_pct, stock.ema50_gap_pct, stock.pending.join("；"),
    stock.volume_ratio == null ? null : stock.volume_ratio * 100,
    stock.up_down_volume_ratio ?? null,
    stock.heavy_down_days_20d ?? null,
    stock.heavy_down_days_10d ?? null,
    stock.volume_status ? volumeStatusLabels[stock.volume_status] : "",
    stock.daily_close, stock.ema50, stock.ema200, stock.low_52w, stock.high_52w, tradingViewUrl(stock.ticker),
  ]);
  const csv = [header, ...body].map((row) => row.map(csvCell).join(",")).join("\r\n");
  const url = URL.createObjectURL(new Blob(["\uFEFF", csv], { type: "text/csv;charset=utf-8" }));
  const link = document.createElement("a");
  link.href = url;
  link.download = `market-scan-${asOf}.csv`;
  link.click();
  window.setTimeout(() => URL.revokeObjectURL(url), 1000);
}
