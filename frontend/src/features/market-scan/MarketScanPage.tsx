/**
 * Route page for `/market-scan`.
 * Composes `useMarketScan`, the broad-market traffic light (`MarketStatus`), filter form
 * (`ScanFiltersForm`), live background progress bar, error alerts, partial-coverage banner,
 * and tabbed candidate results (`TrendResults`).
 */

import { number } from "../../shared/format";
import { PageHeader } from "../../shared/PageHeader";
import type { PageMetaItem } from "../../shared/PageHeader";
import { MarketStatus } from "./MarketStatus";
import { ScanFiltersForm } from "./ScanFiltersForm";
import { TrendResults } from "./TrendResults";
import { useMarketScan } from "./useMarketScan";

/** Top-level whole-market trend scanner page component. */
export function MarketScanPage() {
  const { result, job, loading, busy, error, start } = useMarketScan();

  const meta: PageMetaItem[] = [
    {
      label: "大盘状态",
      value: <MarketStatus light={result?.market_light ?? null} hasResult={Boolean(result)} />,
    },
    {
      label: "行情日期",
      value: result?.as_of ? <time dateTime={result.as_of}>{result.as_of}</time> : "—",
    },
  ];
  if (result) {
    meta.push({
      label: result.complete ? "历史核验" : "部分覆盖",
      value: `${number.format(result.history_covered)} / ${number.format(result.history_requested)} 只`,
    });
  }

  const progressPct = job ? Math.round(job.progress * 100) : 0;

  return (
    <>
      <PageHeader
        title="全市场趋势"
        subtitle="全美股趋势筛选 · 上升趋势与接近启动候选 · TradingView"
        meta={meta}
      />
      <div className="panel-stack">
        {loading ? (
          <p className="status-panel" role="status">正在读取上次扫描结果…</p>
        ) : (
          <ScanFiltersForm initial={result?.filters} busy={busy} onStart={start} />
        )}
        {busy && job?.state === "running" && (
          <section className="panel-card progress-card" role="status" aria-label="扫描进度">
            <div className="progress-header">
              <span>{job.message}</span>
              <span>{progressPct}%</span>
            </div>
            <div
              className="progress-track"
              role="progressbar"
              aria-valuemin={0}
              aria-valuemax={100}
              aria-valuenow={progressPct}
            >
              <div className="progress-fill" style={{ width: `${progressPct}%` }} />
            </div>
          </section>
        )}
        {(error || job?.state === "failed") && (
          <p className="alert-banner" role="alert">
            {error || job?.message}
          </p>
        )}
        {result && (
          <section aria-label="候选结果">
            <TrendResults result={result} />
          </section>
        )}
        {!result && !loading && !busy && (
          <p className="status-panel">开始扫描后会显示上升趋势和接近启动的股票。</p>
        )}
      </div>
    </>
  );
}
