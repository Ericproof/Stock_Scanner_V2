"""Daily OHLCV bar alignment and integrity validation against the NYSE calendar.

Clips raw historical bars to the fixed `HISTORY_SESSIONS` window ending on `as_of`
(preventing lookahead), checks for duplicate dates, calendar gaps, non-finite values,
non-positive prices, and impossible OHLCV relationships.
"""

from datetime import date

import numpy as np
import pandas as pd

from .calendar import NEW_YORK, sessions
from .models import HISTORY_SESSIONS, DataProblem

VOLUME_LOOKBACK_SESSIONS = 20
RECENT_DISTRIBUTION_SESSIONS = 10
HEAVY_VOLUME_RATIO = 1.5
DISTRIBUTION_20D_THRESHOLD = 5
DISTRIBUTION_10D_THRESHOLD = 3


def analyze_volume_health(bars: pd.DataFrame) -> dict | None:
    """Compute 20-day volume ratio, Up/Down volume ratio, and distribution warning.

    Flags `"warning"` when the trailing 20 sessions include at least 5 heavy-down days
    (close < prior close and volume >= 150% of prior 20-day average volume) or the
    trailing 10 sessions include at least 3 such days; otherwise `"healthy"`.
    """
    if (
        bars is None
        or len(bars) < VOLUME_LOOKBACK_SESSIONS + 1
        or not {"Close", "Volume"}.issubset(bars.columns)
    ):
        return None
    close = bars["Close"]
    volume = bars["Volume"]
    price_diff = close.diff()
    avg_volume = volume.shift(1).rolling(VOLUME_LOOKBACK_SESSIONS, min_periods=1).mean()
    volume_ratios = volume / avg_volume.replace(0, np.nan)

    recent_volume = volume.tail(VOLUME_LOOKBACK_SESSIONS)
    recent_diff = price_diff.tail(VOLUME_LOOKBACK_SESSIONS)
    recent_ratios = volume_ratios.tail(VOLUME_LOOKBACK_SESSIONS)

    up_volume = float(recent_volume.loc[recent_diff.gt(0)].sum())
    down_volume = float(recent_volume.loc[recent_diff.lt(0)].sum())
    up_down_volume_ratio = float(up_volume / down_volume) if down_volume > 0 else None

    latest_ratio = recent_ratios.iloc[-1]
    volume_ratio = float(latest_ratio) if pd.notna(latest_ratio) and np.isfinite(latest_ratio) else None

    heavy_down = recent_diff.lt(0) & recent_ratios.ge(HEAVY_VOLUME_RATIO)
    heavy_down_days_20d = int(heavy_down.sum())
    heavy_down_days_10d = int(heavy_down.tail(RECENT_DISTRIBUTION_SESSIONS).sum())
    warning = (
        heavy_down_days_20d >= DISTRIBUTION_20D_THRESHOLD
        or heavy_down_days_10d >= DISTRIBUTION_10D_THRESHOLD
    )
    return {
        "volume_ratio": volume_ratio,
        "up_down_volume_ratio": up_down_volume_ratio,
        "heavy_down_days_20d": heavy_down_days_20d,
        "heavy_down_days_10d": heavy_down_days_10d,
        "volume_status": "warning" if warning else "healthy",
    }


def normalize_bars(frame: pd.DataFrame, as_of: date, *, min_sessions=20) -> pd.DataFrame:
    """Normalize timezone/index and verify contiguous, valid OHLCV bars up to `as_of`."""
    required = ["High", "Low", "Close", "Volume"]
    if frame is not None and "Open" in frame.columns:
        required.insert(0, "Open")
    if frame is None or frame.empty or not set(required).issubset(frame.columns):
        raise DataProblem("日线为空或缺少" + "/".join(required))
    bars = frame.copy()
    index = pd.DatetimeIndex(pd.to_datetime(bars.index))
    if index.tz is not None:
        index = index.tz_convert(NEW_YORK).tz_localize(None)
    bars.index = index.normalize()
    start = sessions(as_of, HISTORY_SESSIONS)[0]
    bars = bars.loc[(bars.index.date >= start) & (bars.index.date <= as_of), required].sort_index()
    if bars.index.duplicated().any():
        raise DataProblem("日线日期重复")
    if len(bars) < min_sessions:
        raise DataProblem(f"不足{min_sessions}个完整交易日", expected=True)
    bars = bars.apply(pd.to_numeric, errors="coerce")
    if not np.isfinite(bars.to_numpy()).all():
        raise DataProblem("日线包含缺失或非有限数值")
    # Every date in the bar series must match the exact sequence of NYSE sessions ending on `as_of`.
    if list(bars.index.date) != sessions(as_of, len(bars)):
        raise DataProblem("日线未更新至目标日期或计算窗口存在交易日缺口")
    if (bars[["High", "Low", "Close"]] <= 0).any().any():
        raise DataProblem("日线包含非正价格")
    if (
        (bars.High < bars.Close) | (bars.Low > bars.Close) | (bars.High < bars.Low) | (bars.Volume < 0)
    ).any():
        raise DataProblem("日线高低收盘价或成交量异常")
    if "Open" in bars and ((bars.Open <= 0) | (bars.Open > bars.High) | (bars.Open < bars.Low)).any():
        raise DataProblem("日线开盘价缺失或超出高低价范围")
    return bars
