/**
 * Route page for `/market-scan`.
 * Composes `useMarketScan`, the broad-market traffic light (`MarketStatus`), filter form
 * (`ScanFiltersForm`), live background progress bar, error alerts, partial-coverage banner,
 * and tabbed candidate results (`TrendResults`).
 */

import { number } from "../../shared/format";
import { MarketStatus } from "./MarketStatus";
import { ScanFiltersForm } from "./ScanFiltersForm";
import { TrendResults } from "./TrendResults";
import { useMarketScan } from "./useMarketScan";

/** Top-level whole-market trend scanner page component. */
export function MarketScanPage() {
  const { result, job, loading, busy, error, start } = useMarketScan();

  return (
    <>
      <section className="mb-5 space-y-3">
        <h1>全市场趋势</h1>
        <MarketStatus light={result?.market_light ?? null} date={result?.as_of} />
      </section>
      {loading ? (
        <p className="status-panel" role="status">正在读取上次扫描结果…</p>
      ) : (
        <ScanFiltersForm initial={result?.filters} busy={busy} onStart={start} />
      )}
      {busy && job?.state === "running" && (
        <div className="mt-4 space-y-1.5 text-sm" role="status">
          <div className="flex items-center justify-between gap-3">
            <span>{job.message}</span>
            <span className="tabular-nums">{Math.round(job.progress * 100)}%</span>
          </div>
          <progress aria-label="扫描进度" value={job.progress} max={1} className="block h-2 w-full accent-emerald-600" />
        </div>
      )}
      {(error || job?.state === "failed") && (
        <p className="mt-4 text-sm text-red-700 dark:text-red-300" role="alert">
          {error || job?.message}
        </p>
      )}
      {result && (
        <section className="mt-5" aria-label="候选结果">
          {!result.complete && (
            <p className="mb-2 text-xs text-slate-600 dark:text-slate-300">
              数据部分覆盖 · 已核验 {number.format(result.history_covered)} / {number.format(result.history_requested)} 只
            </p>
          )}
          <TrendResults result={result} />
        </section>
      )}
      {!result && !loading && !busy && (
        <p className="status-panel mt-5">开始扫描后会显示上升趋势和接近启动的股票。</p>
      )}
    </>
  );
}
