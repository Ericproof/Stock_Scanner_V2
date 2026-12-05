/**
 * Reusable single-period performance leaderboard table used by both `IndustryListPage`
 * and `IndustryDetailPage`. Displays a primary label column, one secondary metric column
 * (sample count or market cap), the active period's return and rank, and a comparison
 * column against the broad market benchmark (SPY).
 */

import { useEffect, useRef, useState } from "react";
import type { ReactNode } from "react";

import { formatPercent } from "../../shared/format";
import type { VolumeMetrics } from "../../shared/format";
import { Pagination } from "../../shared/Pagination";
import { VolumeCells, VolumeHeaders } from "../../shared/VolumeCells";
import { benchmarkStatusLabels, benchmarkStatusTooltips, periods } from "./types";
import type { BenchmarkStatus, Performance, Period } from "./types";

const PAGE_SIZE = 50;

interface RankingRow {
  key: string;
  label: ReactNode;
  extra: ReactNode;
  performance: Record<Period, Performance>;
  volume?: VolumeMetrics;
}

interface Props {
  label: string;
  extraLabel: string;
  extraSublabel?: string;
  activePeriod: Period;
  spyReturnPct: number | null;
  showRs?: boolean;
  showVolume?: boolean;
  rows: RankingRow[];
}

const statusTone: Record<BenchmarkStatus, string> = {
  outperform: "positive",
  underperform: "negative",
  flat: "neutral",
};

/** Render a single-period ranking table with SPY comparison (and optional RS/volume) or an empty-state notice. */
export function RankingTable({
  label,
  extraLabel,
  extraSublabel,
  activePeriod,
  spyReturnPct,
  showRs = false,
  showVolume = false,
  rows,
}: Props) {
  const [page, setPage] = useState(1);
  const scrollRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    setPage(1);
  }, [rows, activePeriod]);

  if (rows.length === 0) {
    return <p className="empty-state">这个周期暂无可排名的行情数据。</p>;
  }

  const periodLabel = periods.find(({ id }) => id === activePeriod)?.label ?? activePeriod;
  const isDetailed = showRs || showVolume;
  const totalPages = Math.max(1, Math.ceil(rows.length / PAGE_SIZE));
  const currentPage = Math.min(page, totalPages);
  const visibleRows = rows.slice((currentPage - 1) * PAGE_SIZE, currentPage * PAGE_SIZE);

  function handlePageChange(nextPage: number) {
    setPage(nextPage);
    const el = scrollRef.current;
    if (el && el.getBoundingClientRect().top < 0) {
      el.scrollIntoView({ behavior: "smooth", block: "start" });
    }
  }

  return (
    <>
      <div ref={scrollRef} className="table-scroll" tabIndex={0} aria-label="涨幅排名表">
      <table className={isDetailed ? "ranking-table ranking-table--detailed" : "ranking-table ranking-table--summary"}>
        <colgroup>
          {isDetailed ? (
            <>
              <col style={{ width: "6%" }} />
              <col style={{ width: "19%" }} />
              <col style={{ width: "12.5%" }} />
              <col style={{ width: "11.5%" }} />
              {showRs && <col style={{ width: "11%" }} />}
              <col style={{ width: "16.5%" }} />
              {showVolume && (
                <>
                  <col style={{ width: "10.5%" }} />
                  <col style={{ width: "13%" }} />
                </>
              )}
            </>
          ) : (
            <>
              <col style={{ width: "8%" }} />
              <col style={{ width: "38%" }} />
              <col style={{ width: "16%" }} />
              <col style={{ width: "18%" }} />
              <col style={{ width: "20%" }} />
            </>
          )}
        </colgroup>
        <thead>
          <tr>
            <th scope="col" className="col-left">排名</th>
            <th scope="col" className="col-left">{label}</th>
            <th scope="col">
              <span>{extraLabel}</span>
              {extraSublabel && <small>{extraSublabel}</small>}
            </th>
            <th scope="col" className="active-column" aria-sort="descending">
              <span>{periodLabel}涨幅</span>
              <small>按涨幅排序</small>
            </th>
            {showRs && (
              <th scope="col" title="在全市场市值达标股票中的同期涨幅百分位评分（1–99，越高越强）">
                <span>RS 相对强度</span>
                <small>全市场 1–99</small>
              </th>
            )}
            <th scope="col">
              <span>对比大盘 (SPY)</span>
              <small>{spyReturnPct === null ? "相对强弱" : `SPY ${formatPercent(spyReturnPct)}`}</small>
            </th>
            {showVolume && <VolumeHeaders />}
          </tr>
        </thead>
        <tbody>
          {visibleRows.map((row) => {
            const { return_pct: change, rank, excess_spy_pct: excess, vs_spy: status, rs_score: rs } =
              row.performance[activePeriod];
            const direction = change === null || change === 0 ? "" : change > 0 ? "positive" : "negative";
            const excessDirection = excess === null || excess === 0 ? "" : excess > 0 ? "positive" : "negative";
            return (
              <tr key={row.key}>
                <td className="col-left rank-cell">
                  {rank === null ? "—" : <span aria-label={`第 ${rank} 名`}>#{rank}</span>}
                </td>
                <th scope="row" className="col-left name-cell">{row.label}</th>
                <td className="secondary-cell">{row.extra}</td>
                <td className="active-column">
                  <span className={`pct-value ${direction}`.trim()}>{formatPercent(change)}</span>
                </td>
                {showRs && (
                  <td>
                    {rs == null ? (
                      <span className="secondary-cell">—</span>
                    ) : (
                      <span className={rs >= 80 ? "rs-score positive" : "rs-score"}>{rs}</span>
                    )}
                  </td>
                )}
                <td>
                  {status === null ? (
                    <span className="secondary-cell">—</span>
                  ) : (
                    <div className="spy-cell">
                      <span className={`pct-value spy-excess ${excessDirection}`.trim()}>{formatPercent(excess)}</span>
                      <span
                        className={`spy-badge ${statusTone[status]}`}
                        title={benchmarkStatusTooltips[status]}
                        aria-label={benchmarkStatusTooltips[status]}
                      >
                        {benchmarkStatusLabels[status]}
                      </span>
                    </div>
                  )}
                </td>
                {showVolume && <VolumeCells volume={row.volume} />}
              </tr>
            );
          })}
        </tbody>
      </table>
      </div>
      <Pagination
        page={currentPage}
        pageSize={PAGE_SIZE}
        totalItems={rows.length}
        itemLabel={isDetailed ? "只" : "个"}
        onPageChange={handlePageChange}
      />
    </>
  );
}
