/**
 * Compact header badge displaying the combined broad-market traffic light (green/yellow/red)
 * derived from SPY and QQQ alongside the scan's US trading session date (`as_of`).
 */

import type { MarketLight } from "./types";

const signals: Record<MarketLight, { label: string; tone: string }> = {
  green: { label: "大盘绿灯", tone: "green" },
  yellow: { label: "大盘黄灯", tone: "yellow" },
  red: { label: "大盘红灯", tone: "red" },
};

/** Render the combined market status indicator pill for the page header KPI bar. */
export function MarketStatus({ light, hasResult }: { light: MarketLight | null; hasResult?: boolean }) {
  const signal = light ? signals[light] : null;
  const label = signal?.label ?? (hasResult ? "大盘状态暂缺" : "待扫描");
  const tone = signal?.tone ?? "neutral";
  return (
    <span className={`market-light-pill ${tone}`} title="取 SPY 和 QQQ 中较弱的一档">
      <span aria-hidden="true" className="market-light-dot" />
      <span>{label}</span>
    </span>
  );
}
