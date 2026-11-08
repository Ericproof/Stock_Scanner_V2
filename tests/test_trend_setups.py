from dataclasses import replace

import numpy as np
import pytest

from stock_scanner.domain.metrics import calculate_metrics
from stock_scanner.domain.models import DataProblem, MomentumConfig
from stock_scanner.domain.trend_setups import classify_setup, midterm_values, shortterm_values


def test_optional_ema150_and_midterm_history(make_bars):
    assert calculate_metrics(make_bars(count=25))["ema150"] is None
    with pytest.raises(DataProblem) as error:
        midterm_values(make_bars(count=168), lookback=20)
    assert error.value.expected
    assert midterm_values(make_bars(count=169), lookback=20)["lookback"] == 20


def test_midterm_growing_trend_and_flat_lines(make_bars):
    growing = midterm_values(make_bars(np.geomspace(30, 100, 240)), lookback=20)
    assert growing["ema50"] > growing["ema150"]
    assert growing["ema50_slope_pct"] > 0 and growing["ema150_slope_pct"] > 0
    assert growing["gap_change_pp"] > 0 and growing["above50_pct"] == 100
    flat = midterm_values(make_bars([100] * 200), lookback=20)
    assert flat["gap_pct"] == flat["gap_change_pp"] == 0
    assert flat["above50_pct"] == 0  # 等于EMA50不算严格站在其上。


def test_reclaim_requires_recent_cross_and_hold(make_bars):
    bars = make_bars([100] * 60 + [97, 96, 95, 101, 102])
    recent = shortterm_values(bars, reclaim_days=3)
    assert recent["reclaimed_date"] == bars.index[-2].date().isoformat()
    assert recent["above_both"]
    # 最近窗口没有交叉时，不能把更早一次上穿继续称为“重新站上”。
    old = shortterm_values(make_bars([100] * 60 + [95, 101] + [102] * 6), reclaim_days=3)
    assert old["reclaimed_date"] is None
    failed = shortterm_values(make_bars([100] * 60 + [95, 102, 90]), reclaim_days=3)
    assert failed["reclaimed_date"] is None and not failed["above_both"]


def test_shortterm_cannot_bypass_midterm_even_when_price_near(make_bars):
    result = classify_setup(make_bars([100] * 200), MomentumConfig(setup="shortterm"))
    assert not result["matched"] and result["reason"].startswith("中期前置未通过")


def test_upward_lines_with_contracting_gap_fail(make_bars):
    bars = make_bars(np.r_[np.geomspace(30, 100, 240), np.full(40, 100.0)])
    result = classify_setup(bars, MomentumConfig())
    assert result["ema50"] > result["ema150"]
    assert result["ema50_slope_pct"] > 0 and result["ema150_slope_pct"] > 0
    assert not result["matched"] and "相对间距须扩大" in result["reason"]


def test_reference_ratio_does_not_remove_short_lines_above50_guard(make_bars):
    bars = make_bars(np.r_[np.full(200, 100.0), np.linspace(100, 140, 16), np.full(3, 70.0), 126])
    medium = classify_setup(bars, MomentumConfig())
    assert medium["matched"] and medium["above50_pct"] == 80
    short = classify_setup(bars, MomentumConfig(setup="shortterm"))
    assert short["reclaimed"] and not short["lines_above50"]
    assert not short["matched"] and "EMA10、EMA20" in short["reason"]


@pytest.mark.parametrize("setup", ["midterm", "shortterm"])
@pytest.mark.parametrize("below_days,reference_pct", [(4, 75), (5, 70), (6, 65)])
def test_past_close_ratio_no_longer_filters_either_setup(make_bars, setup, below_days, reference_pct):
    # 历史占比不足80%，但当前多头、向上发散和短期重新站上均成立，两个页面都应保留。
    prices = np.r_[
        np.full(200, 100.0), np.linspace(100, 140, 19 - below_days), np.full(below_days, 95.0), 126.0
    ]
    result = classify_setup(make_bars(prices), MomentumConfig(setup=setup))
    basis = result.get("midterm", result)
    assert basis["above50_pct"] == reference_pct
    assert result["matched"]


def test_current_close_above50_remains_required(make_bars):
    prices = np.r_[np.full(200, 100.0), np.linspace(100, 140, 15), np.full(4, 95.0), 95.0]
    result = classify_setup(make_bars(prices), MomentumConfig())
    assert not result["matched"] and "当前收盘须高于EMA50" in result["reason"]


def test_near_threshold_inclusive_and_reclaim_alternative(make_bars):
    bars = make_bars(np.r_[np.full(220, 100.0), np.linspace(100, 108, 20)])
    values = shortterm_values(bars, 3)
    distance = max(abs(values["distance10_pct"]), abs(values["distance20_pct"]))
    cfg = MomentumConfig(setup="shortterm", near_pct=distance)
    assert classify_setup(bars, cfg)["matched"]
    assert not classify_setup(bars, replace(cfg, near_pct=distance - 0.01))["matched"]
    reclaim = make_bars(np.r_[np.full(220, 100.0), np.linspace(100, 108, 20), 104, 103, 107])
    result = classify_setup(reclaim, replace(cfg, near_pct=0.1))
    assert result["matched"] and result["reclaimed"] and not result["near"]


def test_twenty_bars_near_does_not_fake_reclaim(make_bars):
    values = shortterm_values(make_bars([100] * 20), 3)
    assert values["distance10_pct"] == values["distance20_pct"] == 0
    assert values["reclaimed_date"] is None


@pytest.mark.parametrize(
    "updates",
    [
        {"trend_lookback": 1},
        {"near_pct": 0},
        {"reclaim_days": 0},
        {"setup": "unknown"},
    ],
)
def test_invalid_setup_config(updates):
    with pytest.raises(ValueError):
        MomentumConfig(**updates)
