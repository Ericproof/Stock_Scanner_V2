"""Domain logic for grouping TradingView stocks by industry and ranking equal-weight returns.

Filters stocks below the $5B market-cap floor, maps TradingView's five performance
columns (`1d`, `1w`, `1m`, `3m`, `6m`), computes equal-weight industry averages and
competition ranks (ties share the best rank), and provides a close-price industry
summary for trend scans.
"""

from statistics import mean

import numpy as np
import pandas as pd

from .calendar import sessions
from .metrics import normalize_bars
from .models import INDUSTRY_MIN_CAP_USD, DataProblem
from .uptrend import market_caps, month_start, period_return

# Map the ranking periods to TradingView's snapshot columns.
PERFORMANCE_FIELDS = {
    "1d": "change",
    "1w": "Perf.W",
    "1m": "Perf.1M",
    "3m": "Perf.3M",
    "6m": "Perf.6M",
}
# Treat differences smaller than half a displayed 0.01% step as flat against SPY.
BENCHMARK_FLAT_TOLERANCE = 0.005


def compare_with_benchmark(return_pct, benchmark_pct):
    """Compare a return percentage against SPY, returning `(excess_pct, status)`.

    `status` is `'outperform'`, `'underperform'`, `'flat'`, or `None` when either value is missing.
    """
    if return_pct is None or benchmark_pct is None or pd.isna(return_pct) or pd.isna(benchmark_pct):
        return None, None
    diff = float(return_pct) - float(benchmark_pct)
    if not np.isfinite(diff):
        return None, None
    if abs(diff) < BENCHMARK_FLAT_TOLERANCE:
        return 0.0, "flat"
    return diff, "outperform" if diff > 0 else "underperform"


def rs_scores(series):
    """Compute 1-99 market-wide Relative Strength percentile scores (higher return = higher RS)."""
    valid = series.dropna()
    count = len(valid)
    scores = pd.Series(pd.NA, index=series.index, dtype="Int64")
    if count == 0:
        return scores
    if count == 1:
        scores.loc[valid.index] = 50
        return scores
    ranks = valid.rank(method="average", ascending=True)
    # Match `uptrend.py`: map ascending average ranks 1..count linearly onto 1..99.
    scores.loc[valid.index] = (1 + 98 * (ranks - 1) / (count - 1)).round().astype("Int64")
    return scores


def rank_performance(rows):
    """Rank returns from highest to lowest across all five periods; ties share the best rank."""
    ranked = rows.copy()
    for period in PERFORMANCE_FIELDS:
        ranked[f"rank_{period}"] = ranked[period].rank(method="min", ascending=False).astype("Int64")
    return ranked


def industry_leaderboard(snapshot, as_of):
    """Build the ranked industry overview DataFrame and qualifying member stocks DataFrame."""
    # Apply the same $5B market-cap filter to both industry averages and stock rankings.
    caps = market_caps(snapshot)
    has_industry = snapshot.industry.fillna("").str.strip().ne("")
    qualified = has_industry & caps.ge(INDUSTRY_MIN_CAP_USD)
    stocks = snapshot.loc[qualified, ["ticker", "industry"]].copy()
    stocks["market_cap_usd"] = caps
    same_day = snapshot.snapshot_date.eq(as_of.isoformat())
    for period, source in PERFORMANCE_FIELDS.items():
        values = pd.to_numeric(snapshot.reindex(columns=[source])[source], errors="coerce")
        stocks[period] = values.where(same_day & np.isfinite(values))
        stocks[f"rs_{period}"] = rs_scores(stocks[period])
    grouped = stocks.groupby("industry", sort=True)
    overview = grouped.size().rename("member_count").to_frame()
    # Give each stock with a valid return equal weight within its industry for that period.
    for period in PERFORMANCE_FIELDS:
        returns = grouped[period]
        overview[period] = returns.mean()
        overview[f"samples_{period}"] = returns.count()
    return rank_performance(overview.reset_index()), stocks


def industry_performance(members, histories, as_of):
    """Compute equal-weight 1-day, 1-month, and 3-month returns from Yahoo daily closes."""
    starts = {
        "1天": pd.Timestamp(sessions(as_of, 2)[0]),
        "1个月": month_start(as_of, 1),
        "3个月": month_start(as_of, 3),
    }
    returns = {period: [] for period in starts}
    for ticker in members:
        try:
            bars = normalize_bars(histories.get(ticker), as_of, min_sessions=2)
        except DataProblem:
            continue
        for period, start in starts.items():
            if start in bars.index:
                returns[period].append(100 * period_return(bars, start))
    return {
        "members": len(members),
        "periods": {
            period: {"return_pct": mean(values) if values else None, "count": len(values)}
            for period, values in returns.items()
        },
    }
