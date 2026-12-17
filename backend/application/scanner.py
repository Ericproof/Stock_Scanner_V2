"""Application orchestrator for market, sector, and industry trend scans.

Coordinates the end-to-end pipeline:
1. Resolve the latest completed NYSE session window.
2. Fetch/cache the TradingView stock universe (and optional Yahoo sector membership).
3. Pre-filter candidates, download/verify Yahoo daily OHLCV bars for candidates plus SPY/QQQ.
4. Compute market traffic-light signals, EMA50/EMA200 trend classification, multi-period
   returns/ranks, RS scores, and optional industry summaries.
5. Persist the resulting `ScanResult` atomically into SQLite cache.
"""

import logging
from datetime import date, datetime, timezone
from pathlib import Path

import pandas as pd

from ..data.cache import DEFAULT_CACHE, Cache
from ..data.providers import (
    BARS_VERSION,
    TradingViewProvider,
    YahooHistoryProvider,
    YahooSectorProvider,
    frame_load,
)
from ..domain.calendar import market_window
from ..domain.industry import industry_performance
from ..domain.market_lights import MARKET_TICKERS, market_lights
from ..domain.metrics import VOLUME_LOOKBACK_SESSIONS, analyze_volume_health, normalize_bars
from ..domain.models import HISTORY_SESSIONS, INDUSTRY_MIN_CAP_USD, DataProblem, ScanResult, UptrendConfig
from ..domain.uptrend import evaluate_uptrends, market_caps, select_uptrend_candidates

logger = logging.getLogger(__name__)


def scan(
    config: UptrendConfig,
    *,
    cache_dir=DEFAULT_CACHE,
    force=False,
    progress=None,
    now=None,
    snapshot_provider=None,
    history_provider=None,
    sector_provider=None,
):
    """Run a complete trend scan under a cross-process file lock and save the result."""
    report = progress or (lambda fraction, message: None)
    window = market_window(now)
    cache = Cache(cache_dir)
    tv = snapshot_provider or TradingViewProvider(cache)
    yahoo = history_provider or YahooHistoryProvider(cache)
    with cache.lock("scan"):
        report(0.01, f"目标完整交易日：{window.as_of}")
        snapshot, source_metadata = tv.fetch(window, report, force)
        raw_as_of = source_metadata.get("snapshot_as_of")
        effective_as_of = date.fromisoformat(raw_as_of) if isinstance(raw_as_of, str) else window.as_of
        if effective_as_of != window.as_of:
            report(0.05, f"盘中回退使用最近缓存快照：{effective_as_of}")
        result = ScanResult(effective_as_of, config, metadata=dict(source_metadata))
        if config.sector:
            sectors = sector_provider or YahooSectorProvider(cache)
            snapshot, sector_metadata = sectors.fetch(snapshot, config.sector, effective_as_of, report, force)
            result.metadata.update(sector_metadata)
        members = []
        if config.industry is not None:
            snapshot = snapshot.loc[
                snapshot.industry.eq(config.industry) & market_caps(snapshot).ge(INDUSTRY_MIN_CAP_USD)
            ]
            if snapshot.empty:
                raise DataProblem(
                    f"行业「{config.industry}」暂无市值达到{INDUSTRY_MIN_CAP_USD / 1e8:g}亿美元的股票"
                )
            members = snapshot.ticker.tolist()
        # Narrow the snapshot to eligible candidates before fetching daily OHLCV histories.
        candidates = select_uptrend_candidates(snapshot, result)
        requested = pd.DataFrame(
            {"ticker": list(dict.fromkeys([*MARKET_TICKERS, *candidates.ticker, *members]))}
        )
        histories, history_issues, usage = yahoo.fetch(requested, effective_as_of, report, force)
        scan_tickers = {*MARKET_TICKERS, *candidates.ticker}
        result.issues.extend(issue for issue in history_issues if issue["ticker"] in scan_tickers)
        result.metadata["history_usage"] = usage
        result.metadata["market_lights"] = market_lights(histories, effective_as_of)
        report(0.9, "筛选趋势并计算相对强度")
        evaluate_uptrends(candidates, histories, result)
        if config.industry is not None:
            result.metadata["industry_performance"] = industry_performance(members, histories, effective_as_of)
            result.metadata["industry_min_market_cap_usd"] = INDUSTRY_MIN_CAP_USD
        result.metadata.update(
            {
                "generated_at": datetime.now(timezone.utc).isoformat(),
                "history_window_sessions": HISTORY_SESSIONS,
                "sources": "TradingView股票池及行业分类、Yahoo日线与SPY、QQQ",
            }
        )
        cache.save_result(result)
        report(1, f"完成，保留{len(result.stocks)}只")
    try:
        cache.cleanup_if_due(keep_as_of=effective_as_of)
    except Exception:
        logger.exception("Post-scan SQLite cache cleanup failed")
    return result


def last_result(*, cache_dir=DEFAULT_CACHE, complete_only=False, sector=None, industry=None):
    """Load the latest persisted `ScanResult` for the given scope (market, sector, or industry)."""
    suffix = "complete" if complete_only else "attempt"
    scope = UptrendConfig(sector=sector, industry=industry).result_scope
    payload = Cache(cache_dir).get(f"result:{scope}:{suffix}")
    if (
        payload
        and industry is not None
        and payload.get("metadata", {}).get("industry_min_market_cap_usd") != INDUSTRY_MIN_CAP_USD
    ):
        return None
    return ScanResult.from_payload(payload) if payload else None


def cached_volume_health(as_of, tickers, *, cache_dir=DEFAULT_CACHE):
    """Compute 20-day volume health metrics from cached daily OHLCV bars for `as_of`."""
    unique_tickers = list(dict.fromkeys(tickers))
    if not unique_tickers or not (Path(cache_dir) / "cache.sqlite3").exists():
        return {}
    try:
        cache = Cache(cache_dir)
        keys = {ticker: f"{BARS_VERSION}:{as_of}:{ticker}" for ticker in unique_tickers}
        cached = cache.get_many(keys.values())
    except OSError:
        return {}
    metrics = {}
    for ticker, key in keys.items():
        raw = cached.get(key)
        if not raw:
            continue
        try:
            bars = normalize_bars(frame_load(raw), as_of, min_sessions=VOLUME_LOOKBACK_SESSIONS + 1)
            health = analyze_volume_health(bars)
        except (DataProblem, ValueError):
            continue
        if health is not None:
            metrics[ticker] = health
    return metrics
