/**
 * Data table rendering filtered whole-market trend candidates for a single active period.
 * Shows TradingView chart links, expandable pending-confirmation reasons for `"early"`
 * stocks, sector/industry, market cap, and the selected period's return and rank.
 */

import { useEffect, useRef, useState } from "react";

import { formatPercent, marketCapTable, tradingViewUrl, USD_PER_CAP_UNIT } from "../../shared/format";
import { Pagination } from "../../shared/Pagination";
import { translateIndustry, translateSector } from "../../shared/taxonomy";
import { VolumeCells, VolumeHeaders } from "../../shared/VolumeCells";
import { stockPerformance } from "./results";
import { trendLabels, trendPeriods } from "./types";
import type { TrendPeriod, TrendStock } from "./types";

const PAGE_SIZE = 50;

/** Render the sorted trend candidates table (50 stocks per page) or an empty-state message. */
export function TrendTable({ rows, period }: { rows: TrendStock[]; period: TrendPeriod }) {
  const [page, setPage] = useState(1);
  const scrollRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    setPage(1);
  }, [rows, period]);

  if (!rows.length) {
    return <p className="empty-state">当前条件下没有入选股票。</p>;
  }

  const totalPages = Math.max(1, Math.ceil(rows.length / PAGE_SIZE));
  const currentPage = Math.min(page, totalPages);
  const startIndex = (currentPage - 1) * PAGE_SIZE;
  const visibleRows = rows.slice(startIndex, startIndex + PAGE_SIZE);

  function handlePageChange(nextPage: number) {
    setPage(nextPage);
    const el = scrollRef.current;
    if (el && el.getBoundingClientRect().top < 0) {
      el.scrollIntoView({ behavior: "smooth", block: "start" });
    }
  }

  return (
    <>
      <div ref={scrollRef} className="table-scroll" tabIndex={0} role="region" aria-label="趋势选股结果">
        <table className="trend-table">
        <colgroup>
          <col style={{ width: "16%" }} />
          <col style={{ width: "12%" }} />
          <col style={{ width: "16.5%" }} />
          <col style={{ width: "11%" }} />
          <col style={{ width: "10.5%" }} />
          <col style={{ width: "10%" }} />
          <col style={{ width: "11%" }} />
          <col style={{ width: "13%" }} />
        </colgroup>
        <thead>
          <tr>
            <th scope="col" className="col-left">股票代码</th>
            <th scope="col" className="col-left">候选类型</th>
            <th scope="col" className="col-left">行业 / 板块</th>
            <th scope="col">
              <span>市值</span>
              <small>亿美元</small>
            </th>
            <th scope="col">{trendPeriods[period]}涨幅</th>
            <th scope="col" className="active-column" aria-sort="ascending">
              <span>{trendPeriods[period]}排名</span>
              <small>全市场</small>
            </th>
            <VolumeHeaders />
          </tr>
        </thead>
        <tbody>
          {visibleRows.map((stock) => {
            const perf = stockPerformance(stock, period);
            const direction =
              perf.return_pct === null || perf.return_pct === 0
                ? ""
                : perf.return_pct > 0
                  ? "positive"
                  : "negative";
            const sectorZh = translateSector(stock.sector);
            const industryZh = translateIndustry(stock.industry);
            const rawTaxonomy = [industryZh || stock.industry, sectorZh || stock.sector].filter(Boolean).join(" · ");
            return (
              <tr key={stock.ticker}>
                <th scope="row" className="col-left name-cell">
                  <a
                    href={tradingViewUrl(stock.ticker)}
                    target="_blank"
                    rel="noreferrer"
                    className="ticker-link"
                    title={`在 TradingView 打开 ${stock.ticker}`}
                  >
                    {stock.ticker}
                  </a>
                </th>
                <td className="col-left">
                  {stock.pending.length ? (
                    <details className="trend-details">
                      <summary className="trend-summary" title="点击查看待确认条件">
                        <span className="trend-badge early">
                          <span>{trendLabels[stock.group]}</span>
                          <svg
                            className="trend-chevron"
                            viewBox="0 0 12 12"
                            fill="none"
                            aria-hidden="true"
                          >
                            <path
                              d="M4.5 2.75L7.75 6L4.5 9.25"
                              stroke="currentColor"
                              strokeWidth="1.5"
                              strokeLinecap="round"
                              strokeLinejoin="round"
                            />
                          </svg>
                        </span>
                      </summary>
                      <ul className="trend-pending-list">
                        {stock.pending.map((condition) => <li key={condition}>{condition}</li>)}
                      </ul>
                    </details>
                  ) : (
                    <span className={`trend-badge ${stock.group}`}>{trendLabels[stock.group]}</span>
                  )}
                </td>
                <td className="col-left" title={rawTaxonomy || undefined}>
                  {sectorZh || industryZh ? (
                    <div className="taxonomy-cell">
                      <span className="taxonomy-industry">{industryZh || sectorZh}</span>
                      {sectorZh && industryZh && (
                        <small className="taxonomy-sector">{sectorZh}</small>
                      )}
                    </div>
                  ) : "—"}
                </td>
                <td className="secondary-cell">
                  {stock.market_cap_usd === null
                    ? "—"
                    : marketCapTable.format(stock.market_cap_usd / USD_PER_CAP_UNIT)}
                </td>
                <td className={`pct-value ${direction}`.trim()}>{formatPercent(perf.return_pct)}</td>
                <td className="active-column rank-value">#{perf.rank}</td>
                <VolumeCells volume={stock} />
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
        itemLabel="只"
        onPageChange={handlePageChange}
      />
    </>
  );
}
