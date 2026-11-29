/**
 * Filter form for launching a whole-market trend scan.
 * Initializes inputs from the last saved scan's filters (converting minimum market cap
 * between raw USD and 100M-USD units), disables controls while a scan is running, and
 * emits `ScanFilters` on submission.
 */

import { useState } from "react";
import type { FormEvent } from "react";

import { USD_PER_CAP_UNIT } from "../../shared/format";
import type { ScanFilters } from "./types";

interface Props {
  initial?: ScanFilters;
  busy: boolean;
  onStart: (filters: ScanFilters) => void;
}

/** Screening controls for market cap floor, SPY outperformance, and 52-week high proximity. */
export function ScanFiltersForm({ initial, busy, onStart }: Props) {
  const [cap, setCap] = useState(String((initial?.min_market_cap_usd ?? 0) / USD_PER_CAP_UNIT));
  const [outperformSpy, setOutperformSpy] = useState(initial?.outperform_spy ?? true);
  const [nearHigh, setNearHigh] = useState(initial?.near_high_enabled ?? false);

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy) return;
    onStart({
      min_market_cap_usd: Number(cap) * USD_PER_CAP_UNIT,
      outperform_spy: outperformSpy,
      near_high_enabled: nearHigh,
    });
  }

  return (
    <form onSubmit={submit} className="border-y border-[var(--line)] py-4">
      <fieldset
        disabled={busy}
        className="flex min-w-0 flex-wrap items-center gap-x-7 gap-y-3 text-sm disabled:opacity-70"
      >
        <legend className="sr-only">扫描条件</legend>
        <label className="flex items-center gap-2">
          <span>最低市值（亿美元）</span>
          <input
            type="number"
            min="0"
            step="any"
            inputMode="decimal"
            value={cap}
            onChange={(event) => setCap(event.target.value)}
            className="w-24 rounded-md border border-[var(--line)] bg-[var(--surface)] px-2.5 py-1.5
              tabular-nums focus-visible:outline-2 focus-visible:outline-emerald-600"
          />
        </label>
        <label className="flex items-center gap-2">
          <input
            type="checkbox"
            className="size-4 accent-emerald-600"
            checked={outperformSpy}
            onChange={(event) => setOutperformSpy(event.target.checked)}
          />
          <span>6 个月跑赢 SPY</span>
        </label>
        <label className="flex items-center gap-2">
          <input
            type="checkbox"
            className="size-4 accent-emerald-600"
            checked={nearHigh}
            onChange={(event) => setNearHigh(event.target.checked)}
          />
          <span>距 52 周高点不超过 25%</span>
        </label>
        <button
          type="submit"
          className="ml-auto cursor-pointer rounded-md bg-emerald-600 px-4 py-2
            font-semibold text-white hover:bg-emerald-700 disabled:cursor-wait"
        >
          {busy ? "正在扫描…" : "开始扫描"}
        </button>
      </fieldset>
    </form>
  );
}
