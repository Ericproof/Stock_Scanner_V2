"""完整扫描服务；UI不直接调用行情接口或读写SQLite。"""

from datetime import datetime, timezone

import pandas as pd

from ..data.cache import DEFAULT_CACHE, Cache
from ..data.providers import TradingViewProvider, YahooHistoryProvider, YahooSectorProvider
from ..domain.calendar import market_window, schedule, sessions
from ..domain.metrics import calculate_metrics
from ..domain.models import HISTORY_SESSIONS, PERIOD_MONTHS, SETUPS, DataProblem, MomentumConfig, ScanResult
from ..domain.screening import evaluate_candidates, rank_and_select
from ..domain.trend_setups import classify_setup


def scan(
    config,
    *,
    cache_dir=DEFAULT_CACHE,
    force=False,
    progress=None,
    now=None,
    snapshot_provider=None,
    history_provider=None,
    sector_provider=None,
):
    report = progress or (lambda fraction, message: None)
    window = market_window(now)
    cache = Cache(cache_dir)
    tv = snapshot_provider or TradingViewProvider(cache)
    yahoo = history_provider or YahooHistoryProvider(cache)
    with cache.lock("scan"):
        report(0.01, f"目标完整交易日：{window.as_of}")
        snapshot, source_metadata = tv.fetch(window, report, force)
        if isinstance(config, MomentumConfig) and config.sector is not None:
            sectors = sector_provider or YahooSectorProvider(cache)
            snapshot, sector_metadata = sectors.fetch(snapshot, config.sector, window.as_of, report, force)
            source_metadata = {**source_metadata, **sector_metadata}
        candidates, metadata, issues, stages = rank_and_select(snapshot, config, window.as_of)
        histories, history_issues, usage = yahoo.fetch(candidates, window.as_of, report, force)
        issues.extend(history_issues)
        metrics = {}
        cutoff = (pd.Timestamp(window.as_of) - pd.DateOffset(months=PERIOD_MONTHS[config.period])).date()
        for ticker, bars in list(histories.items()):
            listed = candidates.loc[candidates.ticker.eq(ticker), "listing_date"].iloc[0]
            if pd.notna(listed):
                start = max(pd.Timestamp(listed).date(), sessions(window.as_of, HISTORY_SESSIONS)[0])
                expected = schedule(start, window.as_of)
                if len(expected) and bars.index[0].date() > expected.index[0].date():
                    issues.append(
                        {"ticker": ticker, "reason": "固定历史窗口前端缺失，无法稳定初始化EMA", "fatal": True}
                    )
                    del histories[ticker]
                    continue
            if bars.index[0].date() > cutoff:
                issues.append({"ticker": ticker, "reason": "实际日线历史不足所选涨幅周期", "fatal": False})
                del histories[ticker]
                continue
            metrics[ticker] = calculate_metrics(bars)
            if isinstance(config, MomentumConfig):
                try:
                    metrics[ticker]["trend_setup"] = classify_setup(bars, config)
                except DataProblem as error:
                    # 长均线历史不足只淘汰当前情形，不影响可独立运行的短期及整理扫描。
                    if not error.expected:
                        raise
                    metrics[ticker]["trend_setup"] = {
                        "setup": config.setup,
                        "matched": False,
                        "reason": str(error),
                        "available": False,
                    }
        report(0.9, "核对基础条件与均线情形或整理结构")
        result = evaluate_candidates(
            candidates, metrics, histories, config, window.as_of, metadata, issues, stages
        )
        result.metadata.update(
            {
                **source_metadata,
                "history_usage": usage,
                "history_requested": len(candidates),
                "history_covered": len(metrics),
                "generated_at": datetime.now(timezone.utc).isoformat(),
                "sources": "TradingView原生月度涨幅/市值/行业；Yahoo完整日线EMA/ADR/成交额",
                "history_window_sessions": 320,
            }
        )
        cache.save_result(result)
        report(1, f"完成，保留{len(result.stocks)}只")
        return result


def last_result(mode, *, cache_dir=DEFAULT_CACHE, complete_only=False, setup="midterm", sector=None):
    if mode not in {"momentum", "consolidation"}:
        raise ValueError("未知页面")
    suffix = "complete" if complete_only else "attempt"
    if mode == "momentum" and setup not in SETUPS:
        raise ValueError("未知扫描情形")
    scope = MomentumConfig(setup=setup, sector=sector).result_scope if mode == "momentum" else mode
    payload = Cache(cache_dir).get(f"result:{scope}:{suffix}")
    return ScanResult.from_payload(payload) if payload else None
