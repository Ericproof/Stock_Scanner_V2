/**
 * Shared page shell for both the industry overview leaderboard and per-industry stock detail page.
 * Renders the optional back link, session metadata (`as_of`, minimum market cap),
 * URL-driven 5-period switcher toolbar, loading count status, and table children.
 */

import type { ReactNode } from "react";
import { Link, useNavigation } from "react-router";

import { formatPercent, marketCap, number, USD_PER_CAP_UNIT } from "../../shared/format";
import { PageHeader } from "../../shared/PageHeader";
import { rankingUrl } from "./loaders";
import { periods } from "./types";
import type { RankingContext } from "./types";

interface Props {
  context: RankingContext;
  title: string;
  path: string;
  shown: number;
  description: string;
  children: ReactNode;
  back?: string;
}

/** Presentational frame wrapping a period-selectable leaderboard table. */
export function RankingPage({ context, title, path, shown, description, children, back }: Props) {
  const navigation = useNavigation();
  // Keep the current rows visible while the next period loads.
  const loading = navigation.state !== "idle";
  const activePeriodLabel = periods.find(({ id }) => id === context.period)?.label ?? context.period;
  const spyDirection =
    context.spy_return_pct === null || context.spy_return_pct === 0
      ? undefined
      : context.spy_return_pct > 0
        ? "positive"
        : "negative";

  return (
    <>
      <PageHeader
        title={title}
        subtitle={description}
        back={back ? { to: back, label: "返回行业榜" } : undefined}
        meta={[
          { label: "美股交易日", value: context.as_of },
          {
            label: "最低市值",
            value: `${marketCap.format(context.min_market_cap_usd / USD_PER_CAP_UNIT)} 亿美元`,
          },
          {
            label: `大盘 SPY（${activePeriodLabel}）`,
            value: formatPercent(context.spy_return_pct),
            valueClassName: spyDirection,
          },
        ]}
      />
      <section className="panel-card" aria-label="涨幅榜" aria-busy={loading}>
        <div className="table-toolbar">
          <div className="toolbar-group">
            <span className="toolbar-label">排名周期</span>
            <nav className="segmented-control" aria-label="排名周期">
              {periods.map(({ id, label }) => (
                <Link
                  key={id}
                  to={rankingUrl(path, id)}
                  className="segmented-item"
                  aria-current={id === context.period ? "page" : undefined}
                  preventScrollReset
                >
                  {label}
                </Link>
              ))}
            </nav>
          </div>
          <span className="count" role="status">
            {loading ? "正在更新…" : `显示 ${number.format(shown)} / ${number.format(context.ranked_count)}`}
          </span>
        </div>
        {children}
      </section>
    </>
  );
}
