"""Broad market traffic-light indicator derived from SPY and QQQ daily bars.

Classifies each benchmark index into green, yellow, or red based on its close vs.
EMA50, EMA50 slope, rolling 25-day heavy-volume distribution days, and a 4-day
consecutive-gain recovery hysteresis out of red. The combined market signal takes
the weaker of SPY and QQQ.
"""

from .metrics import normalize_bars
from .models import DataProblem

SPY_TICKER = "AMEX:SPY"
QQQ_TICKER = "NASDAQ:QQQ"
MARKET_TICKERS = (SPY_TICKER, QQQ_TICKER)
LIGHTS = {"red": "🔴 红灯", "yellow": "🟡 黄灯", "green": "🟢 绿灯"}
VOLUME_WINDOW = 25
HEAVY_DOWN_LIMIT = 5
REBOUND_DAYS = 4


def index_light(bars):
    """Run the traffic-light state machine across an index's normalized daily bars."""
    if len(bars) < 51:
        raise DataProblem("计算 EMA50 方向至少需要 51 根日线")
    ema = bars.Close.ewm(span=50, adjust=False, min_periods=50).mean()
    slope = ema.diff()
    price_change = bars.Close.diff()
    # A distribution ("heavy down") day is a lower close on higher volume than the prior session.
    heavy_down = price_change.lt(0) & bars.Volume.diff().gt(0)
    down_days = heavy_down.rolling(VOLUME_WINDOW).sum()
    raw_red = bars.Close.lt(ema) & slope.lt(0)
    raw_green = bars.Close.gt(ema) & slope.gt(0) & down_days.lt(HEAVY_DOWN_LIMIT)

    # Exiting red requires `REBOUND_DAYS` consecutive up closes, stepping into yellow first.
    light, rebound = "yellow", 0
    for red, green, up in zip(raw_red.iloc[50:], raw_green.iloc[50:], price_change.gt(0).iloc[50:]):
        if red:
            light, rebound = "red", 0
        elif light == "red":
            rebound = rebound + 1 if up else 0
            if rebound == REBOUND_DAYS:
                light, rebound = "yellow", 0
        else:
            light = "green" if green else "yellow"
    return {
        "light": light,
        "close": float(bars.Close.iloc[-1]),
        "ema50": float(ema.iloc[-1]),
        "ema50_change": float(slope.iloc[-1]),
        "heavy_down_days": int(down_days.iloc[-1]),
        "rebound_days": rebound,
        "recovering": light == "red" and not bool(raw_red.iloc[-1]),
    }


def market_lights(histories, as_of):
    """Evaluate SPY and QQQ individually and return the weaker combined market light."""
    indexes = {}
    for ticker in MARKET_TICKERS:
        symbol = ticker.split(":")[-1]
        try:
            bars = normalize_bars(histories.get(ticker), as_of)
            indexes[symbol] = index_light(bars)
        except DataProblem as error:
            indexes[symbol] = {"error": str(error)}
    lights = [index["light"] for index in indexes.values() if "light" in index]
    weakest = min(lights, key=tuple(LIGHTS).index) if len(lights) == len(MARKET_TICKERS) else None
    return {"light": weakest, "indexes": indexes}
