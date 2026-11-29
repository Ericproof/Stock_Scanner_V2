/**
 * Route page for `/industries`.
 * Consumes `loadIndustries` data to display the top 20 industries ranked by equal-weight
 * return, linking each industry row to its detail page while preserving the active period.
 */

import { Link, useLoaderData } from "react-router";

import { number } from "../../shared/format";
import { translateIndustry } from "../../shared/taxonomy";
import { industryPath, loadIndustries, rankingUrl } from "./loaders";
import { RankingPage } from "./RankingPage";
import { RankingTable } from "./RankingTable";

/** Top-level industry leaderboard view. */
export function IndustryListPage() {
  const data = useLoaderData<typeof loadIndustries>();
  return (
    <RankingPage
      context={data}
      title="行业涨幅榜"
      path="/industries"
      shown={data.industries.length}
      description="前 20 个行业 · 成分股等权涨幅 · TradingView"
    >
      <RankingTable
        label="行业"
        extraLabel="有效成分股"
        activePeriod={data.period}
        spyReturnPct={data.spy_return_pct}
        rows={data.industries.map((row) => ({
          key: row.industry,
          label: (
            <Link to={rankingUrl(industryPath(row.industry), data.period)} title={row.industry}>
              {translateIndustry(row.industry)}
            </Link>
          ),
          extra: number.format(row.performance[data.period].sample_count),
          performance: row.performance,
        }))}
      />
    </RankingPage>
  );
}
