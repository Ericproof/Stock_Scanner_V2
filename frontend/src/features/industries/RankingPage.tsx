/**
 * Shared page shell for both the industry overview leaderboard and per-industry stock detail page.
 * Renders the optional back link, session metadata (`as_of`, minimum market cap),
 * URL-driven 5-period switcher toolbar, loading count status, and table children.
 */

import type { ReactNode } from "react";
import { Link, useNavigation } from "react-router";

import { formatPercent, marketCap, number, USD_PER_CAP_UNIT } from "../../shared/format";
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
      {back && <Link className="back-link" to={back}>‹ 返回行业榜</Link>}
      <section className="heading">
        <div>
          <h1>{title}</h1>
          <p>{description}</p>
        </div>
        <dl className="market-meta">
          <div><dt>美股交易日</dt><dd>{context.as_of}</dd></div>
          <div><dt>最低市值</dt><dd>{marketCap.format(context.min_market_cap_usd / USD_PER_CAP_UNIT)} 亿美元</dd></div>
          <div>
            <dt>大盘 SPY（{activePeriodLabel}）</dt>
            <dd className={spyDirection}>{formatPercent(context.spy_return_pct)}</dd>
          </div>
        </dl>
      </section>
      <section className="ranking-panel" aria-label="涨幅榜" aria-busy={loading}>
        <div className="table-toolbar">
          <nav className="period-selector" aria-label="排名周期">
            {periods.map(({ id, label }) => (
              <Link
                key={id}
                to={rankingUrl(path, id)}
                aria-current={id === context.period ? "page" : undefined}
                preventScrollReset
              >
                {label}
              </Link>
            ))}
          </nav>
          <span className="count" role="status">
            {loading ? "正在更新…" : `显示 ${number.format(shown)} / ${number.format(context.ranked_count)}`}
          </span>
        </div>
        {children}
      </section>
    </>
  );
}
