/**
 * Tabbed results container for the whole-market trend scanner.
 * Groups candidates into All / Confirmed Uptrend / Early Near-Start tabs using Headless UI,
 * sorts rows client-side by the selected lookback period (defaulting to 1 month), and
 * wires the CSV export button to the currently visible tab.
 */

import { Tab, TabGroup, TabList, TabPanel, TabPanels } from "@headlessui/react";
import { useMemo, useState } from "react";

import { number } from "../../shared/format";
import { downloadResult, sortStocks } from "./results";
import { TrendTable } from "./TrendTable";
import { trendLabels, trendPeriodIds, trendPeriods } from "./types";
import type { MarketScanResult, TrendGroup, TrendPeriod } from "./types";

const tabs: Array<"all" | TrendGroup> = ["all", "confirmed", "early"];

/** Interactive tabs, period selector, CSV exporter, and table panel for scan results. */
export function TrendResults({ result }: { result: MarketScanResult }) {
  const [selected, setSelected] = useState(0);
  const [period, setPeriod] = useState<TrendPeriod>("1m");
  const groups = useMemo(() => {
    const ordered = sortStocks(result.stocks, period);
    return {
      all: ordered,
      confirmed: ordered.filter((stock) => stock.group === "confirmed"),
      early: ordered.filter((stock) => stock.group === "early"),
    };
  }, [result.stocks, period]);
  const activeRows = groups[tabs[selected]];

  return (
    <TabGroup selectedIndex={selected} onChange={setSelected}>
      <div className="panel-card">
        <div className="card-tabbar">
          <TabList aria-label="候选类型" className="card-tablist">
            {tabs.map((group) => (
              <Tab key={group} className="card-tab">
                <span>{group === "all" ? "全部" : trendLabels[group]}</span>
                <span className="tab-count">{number.format(groups[group].length)}</span>
              </Tab>
            ))}
          </TabList>
          <button
            type="button"
            disabled={activeRows.length === 0}
            onClick={() => downloadResult(result.as_of, activeRows)}
            className="btn btn-secondary btn-sm"
          >
            <svg viewBox="0 0 16 16" fill="none" aria-hidden="true">
              <path
                d="M8 2.5V10M8 10L5.25 7.25M8 10L10.75 7.25M3 12.5H13"
                stroke="currentColor"
                strokeWidth="1.5"
                strokeLinecap="round"
                strokeLinejoin="round"
              />
            </svg>
            <span>导出 CSV</span>
          </button>
        </div>
        <div className="table-toolbar">
          <div className="toolbar-group">
            <span className="toolbar-label">排名周期</span>
            <div className="segmented-control" role="group" aria-label="排名周期">
              {trendPeriodIds.map((id) => (
                <button
                  key={id}
                  type="button"
                  className="segmented-item"
                  aria-pressed={id === period}
                  onClick={() => setPeriod(id)}
                >
                  {trendPeriods[id]}
                </button>
              ))}
            </div>
          </div>
          <span className="count">共 {number.format(activeRows.length)} 只</span>
        </div>
        <TabPanels>
          {tabs.map((group) => (
            <TabPanel key={group}>
              {groups.all.length === 0 && result.stocks.length > 0 ? (
                <p className="empty-state">本次结果暂无{trendPeriods[period]}排名。较早的扫描结果可通过重新扫描更新。</p>
              ) : (
                <TrendTable rows={groups[group]} period={period} />
              )}
            </TabPanel>
          ))}
        </TabPanels>
      </div>
    </TabGroup>
  );
}
