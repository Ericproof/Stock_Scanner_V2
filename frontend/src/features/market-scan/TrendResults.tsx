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
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-[var(--line)]">
        <TabList aria-label="候选类型" className="flex flex-wrap gap-5">
          {tabs.map((group) => (
            <Tab
              key={group}
              className="cursor-pointer border-b-2 border-transparent py-2 text-sm font-medium
                text-[var(--muted)] outline-offset-2 hover:text-emerald-950 data-selected:border-emerald-600
                data-selected:text-emerald-700 dark:hover:text-white
                dark:data-selected:border-emerald-400 dark:data-selected:text-emerald-400"
            >
              {group === "all" ? "全部" : trendLabels[group]} {number.format(groups[group].length)}
            </Tab>
          ))}
        </TabList>
        <div className="flex items-center gap-4 py-1 text-sm">
          <label className="flex items-center gap-2">
            <span>排名周期</span>
            <select
              value={period}
              onChange={(event) => setPeriod(event.target.value as TrendPeriod)}
              className="rounded-md border border-[var(--line)] bg-[var(--surface)] px-2 py-1.5"
            >
              {trendPeriodIds.map((id) => <option key={id} value={id}>{trendPeriods[id]}</option>)}
            </select>
          </label>
          <button
            type="button"
            disabled={activeRows.length === 0}
            onClick={() => downloadResult(result.as_of, activeRows)}
            className="cursor-pointer py-1 font-medium text-emerald-700 hover:underline
              disabled:cursor-not-allowed disabled:opacity-45 dark:text-emerald-400"
          >
            导出 CSV
          </button>
        </div>
      </div>
      <TabPanels className="mt-3 rounded-lg border border-[var(--line)] bg-[var(--surface)]">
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
    </TabGroup>
  );
}
