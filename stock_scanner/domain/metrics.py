"""所有价格指标使用同一套完整日线；辅助标签不能变成隐藏条件。"""

from datetime import date

import numpy as np
import pandas as pd

from .calendar import NEW_YORK, sessions
from .models import HISTORY_SESSIONS, DataProblem


def normalize_bars(frame: pd.DataFrame, as_of: date) -> pd.DataFrame:
    required = ["High", "Low", "Close", "Volume"]
    if frame is None or frame.empty or not set(required).issubset(frame.columns):
        raise DataProblem("日线为空或缺少High/Low/Close/Volume")
    bars = frame.copy()
    index = pd.DatetimeIndex(pd.to_datetime(bars.index))
    if index.tz is not None:
        index = index.tz_convert(NEW_YORK).tz_localize(None)
    bars.index = index.normalize()
    start = sessions(as_of, HISTORY_SESSIONS)[0]
    bars = bars.loc[(bars.index.date >= start) & (bars.index.date <= as_of), required].sort_index()
    if bars.index.duplicated().any():
        raise DataProblem("日线日期重复")
    if len(bars) < 20:
        raise DataProblem("不足20个完整交易日", expected=True)
    bars = bars.apply(pd.to_numeric, errors="coerce")
    if not np.isfinite(bars.to_numpy()).all():
        raise DataProblem("日线包含缺失或非有限数值")
    if list(bars.index.date) != sessions(as_of, len(bars)):
        raise DataProblem("日线未更新至目标日期或计算窗口存在交易日缺口")
    if (bars[["High", "Low", "Close"]] <= 0).any().any():
        raise DataProblem("日线包含非正价格")
    if (
        (bars.High < bars.Close) | (bars.Low > bars.Close) | (bars.High < bars.Low) | (bars.Volume < 0)
    ).any():
        raise DataProblem("日线高低收盘价或成交量异常")
    return bars


def calculate_metrics(bars: pd.DataFrame) -> dict:
    """基础指标从20日起计算；中期EMA150及方向所需历史由trend_setups单独核验。"""
    close = float(bars.Close.iloc[-1])
    ranges = bars.High - bars.Low
    values = {
        "daily_close": close,
        "daily_date": bars.index[-1].date().isoformat(),
        "adr20": float(100 * ranges.tail(20).mean() / close),
        "dollar_volume20": float((bars.Close * bars.Volume).tail(20).mean()),
        "history_days": len(bars),
        "ema_start": bars.index[0].date().isoformat(),
        "ema_seed": "首个收盘价；adjust=False",
    }
    # EMA150用于新的中期趋势扫描；历史不足时保留None，由具体模式判断是否必要。
    # 短期扫描及整理页不应仅因缺少这条长均线而自动剔除。
    for span in (10, 20, 50, 150):
        ema = bars.Close.ewm(span=span, adjust=False, min_periods=span).mean()
        values[f"ema{span}"] = float(ema.iloc[-1]) if len(bars) >= span else None
        values[f"ema{span}_change5"] = (
            float(100 * (ema.iloc[-1] / ema.iloc[-6] - 1)) if len(bars) >= span + 5 else None
        )
    values["range5_pct"] = float(100 * (bars.High.tail(5).max() / bars.Low.tail(5).min() - 1))
    # 两段不重叠；不足25日时不补齐、不以极小分母制造比值。
    for field, series in (("range_ratio", 100 * ranges / bars.Close), ("volume_ratio", bars.Volume)):
        baseline = float(series.iloc[-25:-5].mean()) if len(bars) >= 25 else None
        values[field] = float(series.tail(5).mean() / baseline) if baseline else None
    values["structure"] = structure_label(values)
    return values


def structure_label(values):
    e10, e20, e50 = (values.get(f"ema{n}") for n in (10, 20, 50))
    if e10 is None or e20 is None:
        return "辅助均线未提供"
    if e50 is not None and e10 > e20 > e50:
        return "均线多头排列"
    if e50 is not None and 100 * (max(e10, e20, e50) / min(e10, e20, e50) - 1) <= 2:
        return "三线交缠"
    if 100 * (max(e10, e20) / min(e10, e20) - 1) <= 2:
        return "短线交缠"
    return "短线均线上方" if values["daily_close"] > e20 else "EMA20下方"
