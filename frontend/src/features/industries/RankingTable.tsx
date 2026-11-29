/**
 * Reusable single-period performance leaderboard table used by both `IndustryListPage`
 * and `IndustryDetailPage`. Displays a primary label column, one secondary metric column
 * (sample count or market cap), the active period's return and rank, and a comparison
 * column against the broad market benchmark (SPY).
 */

import type { ReactNode } from "react";

import { formatPercent } from "../../shared/format";
import type { VolumeMetrics } from "../../shared/format";
import { VolumeCells, VolumeHeaders } from "../../shared/VolumeCells";
import { benchmarkStatusLabels, periods } from "./types";
import type { BenchmarkStatus, Performance, Period } from "./types";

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
  activePeriod,
  spyReturnPct,
  showRs = false,
  showVolume = false,
  rows,
}: Props) {
  if (rows.length === 0) {
    return <p className="empty-state">这个周期暂无可排名的行情数据。</p>;
  }

  const periodLabel = periods.find(({ id }) => id === activePeriod)?.label ?? activePeriod;

  return (
    <div className="table-scroll" tabIndex={0} aria-label="涨幅排名表">
      <table className="ranking-table">
        <thead>
          <tr>
            <th scope="col">{label}</th>
            <th scope="col">{extraLabel}</th>
            <th scope="col" className="active-column">
              <span>{periodLabel}涨幅</span>
              <small>涨幅 / 排名</small>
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
          {rows.map((row) => {
            const { return_pct: change, rank, excess_spy_pct: excess, vs_spy: status, rs_score: rs } =
              row.performance[activePeriod];
            const direction = change === null || change === 0 ? "" : change > 0 ? "positive" : "negative";
            const excessDirection = excess === null || excess === 0 ? "" : excess > 0 ? "positive" : "negative";
            return (
              <tr key={row.key}>
                <th scope="row">{row.label}</th>
                <td className="secondary-cell">{row.extra}</td>
                <td className="active-column">
                  <span className={direction}>{formatPercent(change)}</span>
                  {rank !== null && <small className="rank" aria-label={`第 ${rank} 名`}>#{rank}</small>}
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
                    <>
                      <span className={excessDirection}>{formatPercent(excess)}</span>
                      <span className={`spy-badge ${statusTone[status]}`}>{benchmarkStatusLabels[status]}</span>
                    </>
                  )}
                </td>
                {showVolume && <VolumeCells volume={row.volume} />}
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}
