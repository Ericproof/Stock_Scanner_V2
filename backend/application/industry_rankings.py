"""Application service that loads industry leaderboard data for the latest complete US session.

Determines the active NYSE trading window, fetches or reuses the cached TradingView
market snapshot and SPY benchmark performance, and delegates equal-weight industry
aggregation and ranking to the domain layer.
"""

from requests.exceptions import RequestException

from ..data.cache import DEFAULT_CACHE, Cache
from ..data.providers import TradingViewProvider
from ..domain.calendar import market_window
from ..domain.industry import PERFORMANCE_FIELDS, industry_leaderboard


def load_industry_rankings(*, cache_dir=DEFAULT_CACHE, now=None):
    """Return `(as_of, overview_df, stocks_df, spy_returns)` for the latest complete US trading day."""
    window = market_window(now)
    provider = TradingViewProvider(Cache(cache_dir))
    # Reuse the session snapshot when it includes all five return periods.
    snapshot, _ = provider.fetch(window, lambda *_: None, require_performance=True)
    try:
        spy_returns = provider.fetch_benchmark(window)
    except (RequestException, OSError):
        spy_returns = {period: None for period in PERFORMANCE_FIELDS}
    overview, stocks = industry_leaderboard(snapshot, window.as_of)
    return window.as_of, overview, stocks, spy_returns
