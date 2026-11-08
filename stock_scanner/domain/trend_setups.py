"""中期多头与短期动态均线区的量化依据。

这里只计算可核验的值；观察周期和门槛由扫描配置显式传入，不根据结果只数调整。
"""

import numpy as np
import pandas as pd

from .models import DataProblem


def ema_series(bars: pd.DataFrame, span: int) -> pd.Series:
    """沿用全项目固定历史窗口及首个收盘价初始化口径。"""
    return bars.Close.ewm(span=span, adjust=False, min_periods=span).mean()


def midterm_values(bars: pd.DataFrame, lookback: int) -> dict:
    """最近lookback个交易日的方向、发散变化；上方收盘占比仅作参考。

    斜率使用全部窗口均线值线性回归后归一化为每日百分比，避免图表缩放改变视觉角度。
    两线间距按EMA150归一化；发散是间距较窗口起点扩大，不要求每天严格单调扩大。
    """
    required = 150 + lookback - 1
    if len(bars) < required:
        raise DataProblem(f"中期扫描需至少{required}个完整交易日以核验EMA150与方向", expected=True)
    fast = ema_series(bars, 50).tail(lookback)
    slow = ema_series(bars, 150).tail(lookback)
    x = np.arange(lookback, dtype=float)
    x -= x.mean()

    def slope_pct(values):
        prices = values.to_numpy()
        slope = np.dot(x, prices) / np.dot(x, x)
        return float(100 * slope / prices.mean())

    gap = 100 * (fast / slow - 1)
    above = bars.Close.tail(lookback) > fast
    return {
        "lookback": lookback,
        "ema50": float(fast.iloc[-1]),
        "ema150": float(slow.iloc[-1]),
        "ema50_slope_pct": slope_pct(fast),
        "ema150_slope_pct": slope_pct(slow),
        "gap_pct": float(gap.iloc[-1]),
        "gap_change_pp": float(gap.iloc[-1] - gap.iloc[0]),
        "above50_pct": float(100 * above.mean()),
        "close_above50": bool(bars.Close.iloc[-1] > fast.iloc[-1]),
    }


def shortterm_values(bars: pd.DataFrame, reclaim_days: int) -> dict:
    """价格到两条动态均线的相对距离，以及最近窗口是否发生重新站上。

    重新站上要求：某日收盘从未同时高于两线，变为同时严格高于两线，
    且从那天起直到扫描日每个收盘均在两线上方，避免已跌回的旧信号继续通过。
    """
    if len(bars) < 20:
        raise DataProblem("短期扫描需至少20个完整交易日以核验EMA20", expected=True)
    ema10 = ema_series(bars, 10)
    ema20 = ema_series(bars, 20)
    price = float(bars.Close.iloc[-1])
    above = (bars.Close > ema10) & (bars.Close > ema20)
    crossed = above & ~above.shift(1, fill_value=False)
    reclaimed_date = None
    # 最多检查配置指定的近期窗口，不能从任意历史日期找一次旧突破来凑合。
    # 第20日刚初始化EMA20时，不能把昨日的未提供误当作一次上穿；贴合分支仍可使用。
    for position in range(max(20, len(bars) - reclaim_days), len(bars)):
        if crossed.iloc[position] and above.iloc[position:].all():
            reclaimed_date = bars.index[position].date().isoformat()
    return {
        "ema10": float(ema10.iloc[-1]),
        "ema20": float(ema20.iloc[-1]),
        "distance10_pct": float(100 * (price / ema10.iloc[-1] - 1)),
        "distance20_pct": float(100 * (price / ema20.iloc[-1] - 1)),
        "above_both": bool(above.iloc[-1]),
        "reclaimed_date": reclaimed_date,
        "reclaim_days": reclaim_days,
    }


def classify_setup(bars, config):
    """递进扫描：第二种先通过第一种全部门槛，再判断短期价格与均线关系。"""
    midterm = midterm_values(bars, config.trend_lookback)
    checks = {
        "EMA50须严格高于EMA150": midterm["ema50"] > midterm["ema150"],
        "EMA50斜率须向上": midterm["ema50_slope_pct"] > 0,
        "EMA150斜率须向上": midterm["ema150_slope_pct"] > 0,
        "EMA50/150相对间距须扩大": midterm["gap_change_pp"] > 0,
        "当前收盘须高于EMA50": midterm["close_above50"],
    }
    failed = [reason for reason, passed in checks.items() if not passed]
    if config.setup == "midterm":
        return {
            "setup": config.setup,
            "matched": not failed,
            "label": "中期多头·向上发散",
            "reason": "；".join(failed),
            **midterm,
        }
    if failed:
        return {
            "setup": config.setup,
            "matched": False,
            "label": "短期动态区",
            "reason": "中期前置未通过：" + "；".join(failed),
            "midterm": midterm,
        }
    values = shortterm_values(bars, config.reclaim_days)
    # 用户要求短期均线也位于EMA50上方；仅满足价格贴合不能绕过这条门槛。
    lines_above50 = min(values["ema10"], values["ema20"]) > midterm["ema50"]
    # 贴合按两线各自的距离判断，允许价格轻微位于线下；重新站上要求收盘保持在线上。
    near = max(abs(values["distance10_pct"]), abs(values["distance20_pct"])) <= config.near_pct + 1e-10
    reclaim = values["reclaimed_date"] is not None
    label = (
        "短期动态区·贴合并重新站上"
        if near and reclaim
        else ("短期动态区·贴合两线" if near else "短期动态区·重新站上")
    )
    reason = (
        "EMA10、EMA20须同时高于EMA50"
        if not lines_above50
        else ("未贴合EMA10/20，且近期未重新站上并保持" if not (near or reclaim) else "")
    )
    return {
        "setup": config.setup,
        "matched": lines_above50 and (near or reclaim),
        "near": near,
        "reclaimed": reclaim,
        "lines_above50": lines_above50,
        "label": label,
        "reason": reason,
        "midterm": midterm,
        **values,
    }
