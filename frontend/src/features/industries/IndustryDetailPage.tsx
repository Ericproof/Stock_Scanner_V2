/**
 * Route page for `/industries/:industry`.
 * Consumes `loadStocks` data to display the top 50 qualifying stocks (>= $5B market cap)
 * within the selected industry, with external links to each ticker's TradingView chart.
 */

import { useLoaderData } from "react-router";

import { marketCapTable, number, tradingViewUrl, USD_PER_CAP_UNIT } from "../../shared/format";
import { translateIndustry } from "../../shared/taxonomy";
import { industryPath, loadStocks, rankingUrl } from "./loaders";
import { RankingPage } from "./RankingPage";
import { RankingTable } from "./RankingTable";

/** Single-industry constituent stock leaderboard view. */
export function IndustryDetailPage() {
  const data = useLoaderData<typeof loadStocks>();
  const industryZh = translateIndustry(data.industry);
  const subtitlePrefix = industryZh !== data.industry ? `${data.industry} · ` : "";
  return (
    <RankingPage
      context={data}
      title={industryZh}
      path={industryPath(data.industry)}
      back={rankingUrl("/industries", data.period)}
      shown={data.stocks.length}
      description={`${subtitlePrefix}个股涨幅榜 · 前 50 只 · ${number.format(data.member_count)} 只达到市值门槛`}
    >
      <RankingTable
        label="股票代码"
        extraLabel="市值"
        extraSublabel="亿美元"
        activePeriod={data.period}
        spyReturnPct={data.spy_return_pct}
        showRs
        showVolume
        rows={data.stocks.map((stock) => ({
          key: stock.ticker,
          label: (
            <a
              href={tradingViewUrl(stock.ticker)}
              target="_blank"
              rel="noreferrer"
              className="ticker-link"
              title={`在 TradingView 打开 ${stock.ticker}`}
            >
              {stock.ticker}
            </a>
          ),
          extra: marketCapTable.format(stock.market_cap_usd / USD_PER_CAP_UNIT),
          performance: stock.performance,
          volume: stock,
        }))}
      />
    </RankingPage>
  );
}
