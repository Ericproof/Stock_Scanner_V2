"""NYSE trading calendar helpers handling holidays, daylight saving time, and early closes.

Determines the latest completed US market session (`as_of`), applying a 30-minute
post-close buffer before marking a session ready, and prevents intraday live feeds
from overwriting the previous trading day's snapshot.
"""

from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from functools import lru_cache
from zoneinfo import ZoneInfo

import pandas_market_calendars as mcal

NEW_YORK = ZoneInfo("America/New_York")


@lru_cache(maxsize=64)
def schedule(start: date, end: date):
    """Return the cached NYSE market open/close schedule between `start` and `end`."""
    return mcal.get_calendar("NYSE").schedule(start_date=start, end_date=end)


def sessions(as_of: date, count: int) -> list[date]:
    """Return the `count` most recent NYSE trading dates ending on or before `as_of`."""
    table = schedule(as_of - timedelta(days=count * 2 + 30), as_of)
    return list(table.index.date[-count:])


@dataclass(frozen=True)
class MarketWindow:
    """Resolved target trading session and whether live refresh is currently safe."""

    as_of: date
    can_refresh: bool
    next_ready: datetime | None


def market_window(now: datetime | None = None) -> MarketWindow:
    """Compute the latest completed NYSE session and refresh eligibility for `now`."""
    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None:
        raise ValueError("时间必须包含时区")
    today = now.astimezone(NEW_YORK).date()
    table = schedule(today - timedelta(days=20), today + timedelta(days=10))
    # Wait 30 minutes after official close so end-of-day data feeds settle.
    ready = table.market_close + timedelta(minutes=30)
    done = ready.loc[ready <= now]
    as_of = done.index[-1].date()
    # Weekends/after-hours can refresh `as_of`; once a new session opens, live feeds no longer match `as_of`.
    opened = table.loc[table.market_open <= now]
    can_refresh = opened.index[-1].date() == as_of
    future = ready.loc[ready > now]
    return MarketWindow(as_of, can_refresh, future.iloc[0].to_pydatetime() if len(future) else None)
