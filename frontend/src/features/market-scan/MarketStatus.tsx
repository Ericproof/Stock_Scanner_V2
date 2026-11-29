/**
 * Compact header badge displaying the combined broad-market traffic light (green/yellow/red)
 * derived from SPY and QQQ alongside the scan's US trading session date (`as_of`).
 */

import type { MarketLight } from "./types";

const signals: Record<MarketLight, { label: string; color: string }> = {
  green: { label: "大盘绿灯", color: "bg-emerald-500" },
  yellow: { label: "大盘黄灯", color: "bg-amber-500" },
  red: { label: "大盘红灯", color: "bg-red-500" },
};

/** Render the combined market status indicator and optional session date. */
export function MarketStatus({ light, date }: { light: MarketLight | null; date?: string }) {
  const signal = light ? signals[light] : null;
  return (
    <div className="flex flex-wrap items-center justify-between gap-2 text-sm">
      {/* The API already selects the weaker of the SPY and QQQ signals. */}
      <span className="inline-flex items-center gap-2 font-medium" title="取 SPY 和 QQQ 中较弱的一档">
        <span aria-hidden="true" className={`size-2.5 rounded-full ${signal?.color ?? "bg-slate-400"}`} />
        {signal?.label ?? (date ? "大盘状态暂缺" : "大盘状态 · 待扫描")}
      </span>
      {date && <span className="text-slate-600 dark:text-slate-300">行情日期 <time dateTime={date}>{date}</time></span>}
    </div>
  );
}
