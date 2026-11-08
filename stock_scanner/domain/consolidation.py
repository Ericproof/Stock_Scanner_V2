"""上涨后整理观察：先证实上涨，再顺序跟踪母区，最后检查末端停顿。

这是宽覆盖观察规则，不是VCP识别器。所有极值确认仅使用输入截至日的日线。
"""

import numpy as np
import pandas as pd

from .models import ConsolidationConfig


def terminal_window(closes: np.ndarray, config: ConsolidationConfig) -> dict:
    """对数回归用窗口内全部收盘价，避免首尾恰巧相近掩盖中间趋势。"""
    n = len(closes)
    x = np.arange(n, dtype=float)
    x -= x.mean()
    slope = float(np.dot(x, np.log(closes)) / np.dot(x, x))
    price_range = float(100 * (closes.max() / closes.min() - 1))
    drift = float(100 * np.expm1(slope * (n - 1)))
    return {
        "days": n,
        "close_range": price_range,
        "drift": drift,
        "passed": price_range <= config.range_max and abs(drift) <= config.drift_max,
    }


def track_zone(bars: pd.DataFrame, peak: int, config: ConsolidationConfig) -> dict:
    """按时间前进，比较当天收盘后才更新上沿；突破尝试的上沿冻结到次日。

    若把当日新高先纳入上沿，当天将永远无法突破自己的最高价。
    """
    high = bars.High.to_numpy()
    low = bars.Low.to_numpy()
    close = bars.Close.to_numpy()
    upper = float(high[peak])
    mother_high = upper
    lowest = float(low[peak])
    drawdown = 0.0
    frozen = None
    streak = 0
    for i in range(peak + 1, len(bars)):
        prior_upper = upper if frozen is None else frozen
        lowest = min(lowest, float(low[i]))
        # 最大回撤按“已知高点→后续低点”的顺序累计，区间内的新高也影响后续深度。
        drawdown = max(drawdown, 100 * (mother_high - float(low[i])) / mother_high)
        if config.drawdown_max is not None and drawdown > config.drawdown_max:
            return {
                "ended": i,
                "end_reason": "回撤超过上限",
                "upper": prior_upper,
                "drawdown": drawdown,
                "mother_high": mother_high,
                "lower": lowest,
                "attempt": False,
            }
        if close[i] > prior_upper * 1.01:
            streak += 1
            frozen = prior_upper
            if streak == 2:
                return {
                    "ended": i,
                    "end_reason": "连续两日收盘突破母区上沿1%",
                    "upper": prior_upper,
                    "drawdown": drawdown,
                    "mother_high": mother_high,
                    "lower": lowest,
                    "attempt": False,
                }
        else:
            streak = 0
            frozen = None
        # 失败的单日尝试也要纳入后续历史区间，但不能抬高尝试中的冻结上沿。
        upper = max(upper, float(high[i]))
        mother_high = max(mother_high, float(high[i]))
    return {
        "ended": None,
        "upper": frozen if frozen is not None else upper,
        "drawdown": drawdown,
        "mother_high": mother_high,
        "lower": lowest,
        "attempt": streak == 1,
    }


def _find_current(bars: pd.DataFrame, config: ConsolidationConfig) -> tuple[list[dict], list[str]]:
    close = bars.Close.to_numpy()
    high = bars.High.to_numpy()
    candidates, zones, rejected = [], [], []
    # 扫描整个固定历史窗口，不只看最近max_days，防止旧母区被人为截成新整理。
    for p in range(2, len(bars) - 2):
        if not (high[p] >= high[p - 2 : p].max() and high[p] > high[p + 1 : p + 3].max()):
            continue
        rally20 = float(100 * (close[p] / close[p - 20] - 1)) if p >= 20 else None
        rally60 = float(100 * (close[p] / close[p - 60] - 1)) if p >= 60 else None
        branch = (
            20
            if rally20 is not None and rally20 >= config.rally20_min
            else (60 if rally60 is not None and rally60 >= config.rally60_min else None)
        )
        if branch is None:
            continue
        # 母区建立后，其中的高点仍属于同一母区，不能重置持续天数。
        # 旧区确认结束后才可重建，不用“最新高点”掩盖已经持续过久的整理。
        nested = any(
            p >= parent["peak"] + 3 and (parent["ended"] is None or p <= parent["ended"]) for parent in zones
        )
        if nested:
            continue
        state = track_zone(bars, p, config)
        zones.append({"peak": p, "ended": state["ended"]})
        days = len(bars) - 1 - p
        if state["ended"] is not None:
            rejected.append(state["end_reason"])
            continue
        if not config.min_days <= days <= config.max_days:
            rejected.append("整理持续时间不在所选范围")
            continue
        m = min(10, days)
        windows = [terminal_window(close[-m:], config)]
        # 只允许两个固定窗口，不在任意长度中挑选看起来最漂亮的答案。
        if days > 10 and not windows[0]["passed"]:
            windows.append(terminal_window(close[-5:], config))
        passed = next((w for w in windows if w["passed"]), None)
        if passed is None:
            rejected.append("末端收盘区间或拟合漂移超出上限")
            continue
        candidates.append(
            {
                "anchor_date": bars.index[p].date().isoformat(),
                "anchor_close": float(close[p]),
                "anchor_high": float(high[p]),
                "rally_start": bars.index[p - branch].date().isoformat(),
                "rally_branch": branch,
                "rally20": rally20,
                "rally60": rally60,
                "base_start": bars.index[p + 1].date().isoformat(),
                "base_end": bars.index[-1].date().isoformat(),
                "base_days": days,
                "upper": state["upper"],
                "drawdown": state["drawdown"],
                "mother_high": state["mother_high"],
                "lower": state["lower"],
                "windows": windows,
                "passed_window": passed["days"],
                "phase": "早期整理观察" if days <= 10 else ("持续整理" if days <= 80 else "较长整理"),
                "status": "上沿突破尝试" if state["attempt"] else "整理中",
                "active": not state["attempt"],
            }
        )
    candidates.sort(key=lambda c: (c["anchor_close"], c["anchor_date"]), reverse=True)
    return candidates, rejected


def analyze_consolidation(bars: pd.DataFrame, config: ConsolidationConfig) -> dict:
    candidates, rejected = _find_current(bars, config)
    if candidates:
        return {"matched": True, **candidates[0], "other_windows": candidates[1:]}
    # 先核验昨日是否成立，再检查今日离开，不能先让今日满足停顿条件。
    previous, _ = _find_current(bars.iloc[:-1], config)
    if not previous and len(bars) >= 25:
        # 昨日大幅突破可能已经不满足末端停顿；从前日母区恢复昨日的尝试，
        # 以便今日第二根突破K线仍能确认离开，而不是没有说明地消失。
        earlier, _ = _find_current(bars.iloc[:-2], config)
        if earlier and earlier[0]["active"]:
            prior = earlier[0]
            yesterday = bars.iloc[-2]
            depth = max(
                prior["drawdown"], 100 * (prior["mother_high"] - float(yesterday.Low)) / prior["mother_high"]
            )
            if float(yesterday.Close) > prior["upper"] * 1.01 and (
                config.drawdown_max is None or depth <= config.drawdown_max
            ):
                previous = [{**prior, "status": "上沿突破尝试", "drawdown": depth}]
    if previous:
        prior = previous[0]
        today = float(bars.Close.iloc[-1])
        low = float(bars.Low.iloc[-1])
        depth = max(prior["drawdown"], 100 * (prior["mother_high"] - low) / prior["mother_high"])
        invalid = config.drawdown_max is not None and depth > config.drawdown_max
        if today > prior["upper"] * 1.01 or invalid:
            # 第一次离开时保存母区但仅标为尝试；连续两日确认后才结束母区。
            status = (
                "整理失效"
                if invalid
                else ("离开整理区" if prior["status"] == "上沿突破尝试" else "上沿突破尝试")
            )
            return {
                "matched": True,
                **prior,
                "active": False,
                "status": status,
                "transition_date": bars.index[-1].date().isoformat(),
                "drawdown": depth,
                "other_windows": [],
            }
    return {
        "matched": False,
        "reason": "；".join(dict.fromkeys(rejected)) if rejected else "未找到整理前达到涨幅要求的已确认高点",
    }
