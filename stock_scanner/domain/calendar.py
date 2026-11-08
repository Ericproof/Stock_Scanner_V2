"""NYSE 实际交易日历，包含节假日、夏令时及提前收盘。"""

from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from functools import lru_cache
from zoneinfo import ZoneInfo

import pandas_market_calendars as mcal

NEW_YORK = ZoneInfo("America/New_York")


@lru_cache(maxsize=64)
def schedule(start: date, end: date):
    return mcal.get_calendar("NYSE").schedule(start_date=start, end_date=end)


def sessions(as_of: date, count: int) -> list[date]:
    table = schedule(as_of - timedelta(days=count * 2 + 30), as_of)
    return list(table.index.date[-count:])


@dataclass(frozen=True)
class MarketWindow:
    as_of: date
    can_refresh: bool
    next_ready: datetime | None


def market_window(now: datetime | None = None) -> MarketWindow:
    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None:
        raise ValueError("时间必须包含时区")
    today = now.astimezone(NEW_YORK).date()
    table = schedule(today - timedelta(days=20), today + timedelta(days=10))
    ready = table.market_close + timedelta(minutes=30)
    done = ready.loc[ready <= now]
    as_of = done.index[-1].date()
    # 周末可读取周五快照；当天开盘后，实时接口已不再代表昨天。
    opened = table.loc[table.market_open <= now]
    can_refresh = opened.index[-1].date() == as_of
    future = ready.loc[ready > now]
    return MarketWindow(as_of, can_refresh, future.iloc[0].to_pydatetime() if len(future) else None)
