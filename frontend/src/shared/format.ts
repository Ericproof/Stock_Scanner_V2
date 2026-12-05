/**
 * Shared number, market-cap, percentage, and external TradingView chart URL formatters
 * reused across both the industry leaderboard and whole-market trend scanner views.
 */

export const number = new Intl.NumberFormat("zh-CN");
export const marketCap = new Intl.NumberFormat("zh-CN", { maximumFractionDigits: 2 });
export const marketCapTable = new Intl.NumberFormat("zh-CN", {
  minimumFractionDigits: 2,
  maximumFractionDigits: 2,
});
/** Conversion factor from raw USD to 100-million USD display units ("亿美元"). */
export const USD_PER_CAP_UNIT = 100_000_000;

const percent = new Intl.NumberFormat("zh-CN", {
  minimumFractionDigits: 2,
  maximumFractionDigits: 2,
  signDisplay: "exceptZero",
});
const ratioPercent = new Intl.NumberFormat("zh-CN", { maximumFractionDigits: 0 });
const ratioDecimal = new Intl.NumberFormat("zh-CN", {
  minimumFractionDigits: 2,
  maximumFractionDigits: 2,
});

export type VolumeStatus = "healthy" | "warning";

export interface VolumeMetrics {
  volume_ratio?: number | null;
  up_down_volume_ratio?: number | null;
  heavy_down_days_20d?: number | null;
  heavy_down_days_10d?: number | null;
  volume_status?: VolumeStatus | null;
}

export const volumeStatusLabels: Record<VolumeStatus, string> = {
  healthy: "健康",
  warning: "可能派发",
};

/** Format a percentage number with sign and two decimals, or an em-dash when null. */
export function formatPercent(value: number | null) {
  // API returns are already percentages.
  return value === null ? "—" : `${percent.format(value)}%`;
}

/** Format a volume ratio (e.g. 1.5 -> "150%"), or an em-dash when unavailable. */
export function formatVolumeRatio(value: number | null | undefined) {
  return value == null ? "—" : `${ratioPercent.format(value * 100)}%`;
}

/** Format a 20-day Up/Down volume ratio (e.g. 1.42), or an em-dash when unavailable. */
export function formatUpDownRatio(value: number | null | undefined) {
  return value == null ? "—" : ratioDecimal.format(value);
}

/** Build a deep link to open the given exchange-qualified ticker on TradingView. */
export function tradingViewUrl(ticker: string) {
  return `https://www.tradingview.com/chart/?symbol=${encodeURIComponent(ticker)}`;
}
