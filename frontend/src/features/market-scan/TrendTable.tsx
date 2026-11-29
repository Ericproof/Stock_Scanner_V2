/**
 * Data table rendering filtered whole-market trend candidates for a single active period.
 * Shows TradingView chart links, expandable pending-confirmation reasons for `"early"`
 * stocks, sector/industry, market cap, and the selected period's return and rank.
 */

import { formatPercent, marketCap, tradingViewUrl, USD_PER_CAP_UNIT } from "../../shared/format";
import { translateIndustry, translateSector } from "../../shared/taxonomy";
import { VolumeCells, VolumeHeaders } from "../../shared/VolumeCells";
import { stockPerformance } from "./results";
import { trendLabels, trendPeriods } from "./types";
import type { TrendPeriod, TrendStock } from "./types";

/** Render the sorted trend candidates table or an empty-state message. */
export function TrendTable({ rows, period }: { rows: TrendStock[]; period: TrendPeriod }) {
  if (!rows.length) {
    return <p className="empty-state">当前条件下没有入选股票。</p>;
  }

  return (
    <div className="table-scroll" tabIndex={0} role="region" aria-label="趋势选股结果">
      <table className="trend-table min-w-[860px]">
        <thead>
          <tr>
            <th scope="col">股票代码</th>
            <th scope="col">候选类型</th>
            <th scope="col">板块 / 行业</th>
            <th scope="col">市值（亿美元）</th>
            <th scope="col">{trendPeriods[period]}涨幅</th>
            <th scope="col" className="active-column" aria-sort="ascending">{trendPeriods[period]}排名</th>
            <VolumeHeaders />
          </tr>
        </thead>
        <tbody>
          {rows.map((stock) => {
            const perf = stockPerformance(stock, period);
            const direction =
              perf.return_pct === null || perf.return_pct === 0
                ? ""
                : perf.return_pct > 0
                  ? "positive"
                  : "negative";
            const sectorZh = translateSector(stock.sector);
            const industryZh = translateIndustry(stock.industry);
            const rawTaxonomy = [stock.sector, stock.industry].filter(Boolean).join(" / ");
            return (
              <tr key={stock.ticker}>
                <th scope="row">
                  <a
                    href={tradingViewUrl(stock.ticker)}
                    target="_blank"
                    rel="noreferrer"
                    className="text-emerald-700 hover:underline dark:text-emerald-400"
                    title={`在 TradingView 打开 ${stock.ticker}`}
                  >
                    {stock.ticker}
                  </a>
                </th>
                <td>
                  {stock.pending.length ? (
                    <details className="max-w-60">
                      <summary className="cursor-pointer">{trendLabels[stock.group]}</summary>
                      <ul className="mt-1.5 space-y-1 whitespace-normal text-xs text-slate-600 dark:text-slate-300">
                        {stock.pending.map((condition) => <li key={condition}>{condition}</li>)}
                      </ul>
                    </details>
                  ) : trendLabels[stock.group]}
                </td>
                <td title={rawTaxonomy || undefined}>
                  {sectorZh || industryZh ? (
                    <div className="taxonomy-cell">
                      <span className="taxonomy-industry">{industryZh || sectorZh}</span>
                      {sectorZh && industryZh && (
                        <small className="taxonomy-sector">{sectorZh}</small>
                      )}
                    </div>
                  ) : "—"}
                </td>
                <td>
                  {stock.market_cap_usd === null ? "—" : marketCap.format(stock.market_cap_usd / USD_PER_CAP_UNIT)}
                </td>
                <td className={direction}>{formatPercent(perf.return_pct)}</td>
                <td>#{perf.rank}</td>
                <VolumeCells volume={stock} />
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}
