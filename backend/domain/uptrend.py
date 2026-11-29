"""Uptrend, near-start ("early"), multi-period return ranking, and SPY relative-strength rules.

Implements the two-stage screening funnel:
1. `select_uptrend_candidates`: Pre-filters the TradingView snapshot by sector, 252-day
   listing history, snapshot date alignment, valid close price, and minimum market cap.
2. `evaluate_uptrends`: Validates Yahoo daily OHLCV bars against TradingView closes,
   classifies each stock via EMA50/EMA200 alignment and 20-day EMA200 slope into
   `confirmed` or `early`, computes 6-period returns/ranks and 1-99 RS scores across the
   entire verified pool, and applies 52-week low/high and SPY outperformance filters.
"""

from bisect import bisect_left
from datetime import timedelta

import numpy as np
import pandas as pd

from .calendar import schedule, sessions
from .market_lights import SPY_TICKER
from .metrics import analyze_volume_health, normalize_bars
from .models import HISTORY_SESSIONS, MARKET_RETURN_PERIODS, UPTREND_GROUPS, DataProblem

YEAR_SESSIONS = 252
SLOPE_SESSIONS = 20
IMPROVEMENT_SESSIONS = 10
NEAR_CROSS_PCT = 2.0
FLAT_SLOPE_PCT = -0.5
ABOVE_LOW_PCT = 30
BELOW_HIGH_PCT = 25


def issue(result, ticker, error):
    """Record a ticker-level data issue on `result`, marking unexpected problems as fatal."""
    result.issues.append({"ticker": ticker, "reason": str(error), "fatal": not error.expected})


def market_caps(snapshot):
    """Extract positive, finite USD market capitalizations from a TradingView snapshot."""
    field = "market_cap_basic" if "market_cap_basic" in snapshot else "market_cap"
    caps = pd.to_numeric(snapshot.reindex(columns=[field])[field], errors="coerce")
    return caps.where(np.isfinite(caps) & caps.gt(0))


def select_uptrend_candidates(snapshot, result):
    """Pre-filter the base TradingView universe before downloading Yahoo daily histories."""
    candidates = snapshot.copy()
    config, as_of = result.config, result.as_of
    result.stages.append({"step": "基础股票池", "remaining": len(candidates)})
    if candidates.ticker.duplicated().any():
        raise DataProblem("基础股票池包含重复完整代码")
    if config.sector:
        if "sector_key" not in candidates:
            raise DataProblem("缺少板块分类")
        candidates = candidates.loc[candidates.sector_key.eq(config.sector)].copy()
        result.stages.append({"step": "所选一级板块", "remaining": len(candidates)})

    candidates["listing_date"] = pd.to_datetime(candidates.listing_date, errors="coerce")
    start = pd.Timestamp(sessions(as_of, YEAR_SESSIONS)[0])
    recent = candidates.listing_date.gt(start)
    for ticker in candidates.loc[recent, "ticker"]:
        issue(result, ticker, DataProblem("上市历史不足252个交易日", expected=True))
    candidates = candidates.loc[~recent].copy()
    candidates["close"] = pd.to_numeric(candidates.close, errors="coerce")
    same_day = candidates.snapshot_date.eq(as_of.isoformat())
    good_price = np.isfinite(candidates.close) & candidates.close.gt(0)
    for ticker in candidates.loc[~same_day, "ticker"]:
        issue(result, ticker, DataProblem("股票池快照日期与目标交易日不一致"))
    for ticker in candidates.loc[same_day & ~good_price, "ticker"]:
        issue(result, ticker, DataProblem("快照收盘价无效"))
    candidates = candidates.loc[same_day & good_price].copy()
    candidates["market_cap_usd"] = market_caps(candidates)
    valid_caps = candidates.market_cap_usd.notna()
    if config.min_market_cap_usd:
        if not candidates.empty and not valid_caps.any():
            raise DataProblem("当前股票池快照缺少有效市值，请在美股收盘后重新获取行情")
        for ticker in candidates.loc[~valid_caps, "ticker"]:
            issue(result, ticker, DataProblem("缺少有效市值，无法核验市值条件"))
        candidates = candidates.loc[candidates.market_cap_usd.ge(config.min_market_cap_usd)]
        result.stages.append({"step": "最低市值达标", "remaining": len(candidates)})
    result.stages.append({"step": "待核验完整日线", "remaining": len(candidates)})
    return candidates


def month_start(as_of, months):
    """Find the last NYSE trading session on or before `as_of` minus `months` calendar months."""
    target = pd.Timestamp(as_of) - pd.DateOffset(months=months)
    return schedule((target - pd.Timedelta(days=14)).date(), target.date()).index[-1]


def period_return(bars, start):
    """Compute the simple close-to-close return from `start` to the latest bar."""
    if start not in bars.index:
        raise DataProblem(f"日线缺少比较起始交易日 {start.date()}")
    return float(bars.Close.iloc[-1] / bars.Close.loc[start] - 1)


def market_period_starts(as_of):
    """Resolve anchor trading dates for all six whole-market scan ranking periods."""
    # Use the previous session for 1d and the last session on or before longer anchors.
    return {
        "1d": pd.Timestamp(sessions(as_of, 2)[0]),
        "1w": pd.Timestamp(sessions(as_of - timedelta(weeks=1), 1)[0]),
        "1m": month_start(as_of, 1),
        "3m": month_start(as_of, 3),
        "6m": month_start(as_of, 6),
        "1y": month_start(as_of, 12),
    }


def analyze_uptrend(bars):
    """Classify one stock's daily bars as `confirmed`, `early`, or None using EMA50/EMA200 rules."""
    if len(bars) < YEAR_SESSIONS:
        raise DataProblem("实际日线历史不足252个交易日", expected=True)
    close = float(bars.Close.iloc[-1])
    short = bars.Close.ewm(span=50, adjust=False).mean()
    long = bars.Close.ewm(span=200, adjust=False).mean()
    ema50, ema200 = float(short.iloc[-1]), float(long.iloc[-1])
    prior = -(IMPROVEMENT_SESSIONS + 1)
    slope = float(100 * (ema200 / long.iloc[-(SLOPE_SESSIONS + 1)] - 1))
    prior_slope = float(100 * (long.iloc[prior] / long.iloc[prior - SLOPE_SESSIONS] - 1))
    gap = 100 * (ema50 / ema200 - 1)
    prior_gap = float(100 * (short.iloc[prior] / long.iloc[prior] - 1))
    above50, crossed, rising = close > ema50, ema50 > ema200, slope > 0
    converging = ema50 >= ema200 * (1 - NEAR_CROSS_PCT / 100) and gap > prior_gap
    flattening = slope >= FLAT_SLOPE_PCT and slope > prior_slope
    group, pending = None, []
    if above50 and crossed and rising:
        group = "confirmed"
    elif above50 and close > ema200 and (crossed or converging) and (rising or flattening):
        group = "early"
        if not crossed:
            pending.append("EMA50 尚未上穿 EMA200")
        if not rising:
            pending.append("EMA200 的20日斜率尚未转正")

    year = bars.tail(YEAR_SESSIONS)
    low, high = float(year.Low.min()), float(year.High.max())
    volume_health = analyze_volume_health(bars) or {}
    return {
        "group": group,
        "pending": pending,
        "daily_close": close,
        "ema50": ema50,
        "ema200": ema200,
        "ema200_change20_pct": slope,
        "ema50_gap_pct": gap,
        "above_52w_low_pct": 100 * (close / low - 1),
        "below_52w_high_pct": 100 * (1 - close / high),
        "low_52w": low,
        "high_52w": high,
        **volume_health,
    }


def evaluate_uptrends(candidates, histories, result):
    """Score, rank, and filter verified candidates against EMA, 52-week range, and SPY rules."""
    config, as_of = result.config, result.as_of
    starts = market_period_starts(as_of)
    start = starts["6m"]
    history_days = sessions(as_of, HISTORY_SESSIONS)
    benchmark = None
    if not candidates.empty and SPY_TICKER in histories:
        try:
            spy = normalize_bars(histories[SPY_TICKER], as_of)
            benchmark = period_return(spy, start)
        except DataProblem as error:
            issue(result, SPY_TICKER, DataProblem(str(error)))
    known_issues = {item["ticker"] for item in result.issues}
    if not candidates.empty and benchmark is None and SPY_TICKER not in known_issues:
        issue(result, SPY_TICKER, DataProblem("缺少 SPY 同期收益"))
    # If SPY benchmark data is missing, mark scan coverage incomplete but still compute peer ranks.
    if benchmark is None:
        for item in result.issues:
            if item["ticker"] == SPY_TICKER:
                item["fatal"] = True

    records = []
    for row in candidates.itertuples(index=False):
        try:
            if row.ticker not in histories:
                if row.ticker not in known_issues:
                    issue(result, row.ticker, DataProblem("未取得日线"))
                continue
            bars = normalize_bars(histories[row.ticker], as_of)
            if abs(bars.Close.iloc[-1] - row.close) > row.close * 0.02 + 1e-10:
                raise DataProblem("Yahoo与TradingView同日收盘偏差超过2%")
            values = analyze_uptrend(bars)
            six_month_return = period_return(bars, start)
            # A stock with less than a year of closes can still rank in shorter periods.
            returns = {
                period: period_return(bars, day)
                for period, day in starts.items()
                if period != "6m" and day in bars.index
            }
            returns["6m"] = six_month_return
        except DataProblem as error:
            issue(result, row.ticker, error)
            continue
        if pd.notna(row.listing_date):
            expected = history_days[bisect_left(history_days, row.listing_date.date())]
            if bars.index[0].date() > expected:
                issue(result, row.ticker, DataProblem(f"历史前端受限，EMA从{bars.index[0].date()}初始化"))
        records.append(
            {
                "ticker": row.ticker,
                "sector": row.sector if pd.notna(row.sector) else "",
                "industry": row.industry if pd.notna(row.industry) else "",
                "sector_key": config.sector,
                "market_cap_usd": float(row.market_cap_usd) if pd.notna(row.market_cap_usd) else None,
                "return_pct": 100 * six_month_return,
                "returns_pct": {period: 100 * change for period, change in returns.items()},
                "ranks": {},
                "excess_spy_pct": 100 * (six_month_return - benchmark) if benchmark is not None else None,
                **values,
            }
        )

    # Rank across all verified candidates before applying trend/range/benchmark filters.
    n = len(records)
    for period in MARKET_RETURN_PERIODS:
        changes = pd.Series([row["returns_pct"].get(period) for row in records], dtype=float)
        for row, rank in zip(records, changes.rank(method="min", ascending=False)):
            if pd.notna(rank):
                row["ranks"][period] = int(rank)
    ranks = pd.Series([row["return_pct"] for row in records], dtype=float).rank(method="average")
    for row, rank in zip(records, ranks):
        row["rs_score"] = round(1 + 98 * (rank - 1) / (n - 1)) if n > 1 else 50

    remaining = records
    filters = [
        ("符合所选趋势类型", lambda r: r["group"] in config.groups),
        (
            f"较52周低点上涨至少{ABOVE_LOW_PCT}%",
            lambda r: r["daily_close"] >= r["low_52w"] * (1 + ABOVE_LOW_PCT / 100),
        ),
    ]
    if config.near_high_enabled:
        filters.append(
            (
                f"较52周高点回撤不超过{BELOW_HIGH_PCT}%",
                lambda r: r["daily_close"] >= r["high_52w"] * (1 - BELOW_HIGH_PCT / 100),
            )
        )
    if config.outperform_spy:
        filters.append(
            ("6个月跑赢SPY", lambda r: r["excess_spy_pct"] is not None and r["excess_spy_pct"] > 0)
        )
    result.stages.append({"step": "日线已核验", "remaining": n})
    for step, passes in filters:
        remaining = [row for row in remaining if passes(row)]
        result.stages.append({"step": step, "remaining": len(remaining)})

    group_counts = {key: sum(row["group"] == key for row in remaining) for key in UPTREND_GROUPS}
    remaining.sort(key=lambda r: (r["group"] != "confirmed", -r["return_pct"], r["ticker"]))
    result.stocks = remaining
    result.metadata.update(
        {
            "group_counts": group_counts,
            "history_requested": len(candidates),
            "history_covered": n,
            "benchmark_date_start": start.date().isoformat(),
            "benchmark_return_pct": benchmark * 100 if benchmark is not None else None,
            "rs_reference_count": n,
        }
    )
