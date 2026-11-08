from dataclasses import replace

import numpy as np
import pytest

from stock_scanner.domain.consolidation import analyze_consolidation, terminal_window, track_zone
from stock_scanner.domain.models import ConsolidationConfig


def rising_then(make_bars, tail):
    return make_bars(list(np.linspace(50, 120, 81)) + list(tail))


def test_three_day_early_no_future_or_shrinking_required(make_bars):
    bars = rising_then(make_bars, [116, 116.5, 116])
    result = analyze_consolidation(bars, ConsolidationConfig())
    assert result["matched"] and result["phase"] == "早期整理观察"
    assert result["base_days"] == result["passed_window"] == 3
    assert result["rally_branch"] == 20
    assert result["rally20"] >= 15
    assert not analyze_consolidation(bars.iloc[:-1], ConsolidationConfig())["matched"]


def test_below_ema_and_wide_base_allowed(make_bars):
    bars = rising_then(make_bars, [99, 101, 98, 100, 99, 101, 100, 99, 101, 100, 100])
    result = analyze_consolidation(bars, ConsolidationConfig())
    assert result["matched"] and result["phase"] == "持续整理"
    assert result["drawdown"] < 35


def test_fixed_last_five_branch(make_bars):
    tail = [101] * 20 + [100, 104, 108, 112, 116, 118, 118.1, 117.9, 118, 118]
    result = analyze_consolidation(rising_then(make_bars, tail), ConsolidationConfig())
    assert result["matched"] and result["passed_window"] == 5
    assert not result["windows"][0]["passed"]


def test_no_rally_and_directional_movement(make_bars):
    assert not analyze_consolidation(make_bars([100] * 100), ConsolidationConfig())["matched"]
    bars = rising_then(make_bars, list(np.linspace(80, 110, 12)))
    assert not analyze_consolidation(bars, ConsolidationConfig())["matched"]


def test_drawdown_limit_and_switch(make_bars):
    bars = rising_then(make_bars, [70] * 12)
    assert not analyze_consolidation(bars, ConsolidationConfig())["matched"]
    assert analyze_consolidation(bars, ConsolidationConfig(drawdown_max=None))["matched"]


def test_long_base_not_truncated_to_young_base(make_bars):
    bars = rising_then(make_bars, [116] * 90)
    assert not analyze_consolidation(bars, ConsolidationConfig())["matched"]
    result = analyze_consolidation(bars, ConsolidationConfig(max_days=126))
    assert result["matched"] and result["phase"] == "较长整理"


def test_internal_high_cannot_restart_old_mother(make_bars):
    # 母区第10日形成另一个高点，且从更早上涨起点仍有高涨幅；不能因此少算10天。
    tail = [115] * 9 + [120] + [115] * 75
    bars = rising_then(make_bars, tail)
    assert not analyze_consolidation(bars, ConsolidationConfig())["matched"]


def test_frozen_upper_excludes_current_new_high(make_bars):
    bars = rising_then(make_bars, [116] * 12 + [126, 127])
    first = track_zone(bars.iloc[:-1], 80, ConsolidationConfig())
    assert first["attempt"] and first["upper"] == 122
    second = track_zone(bars, 80, ConsolidationConfig())
    assert second["ended"] == len(bars) - 1
    assert second["upper"] == 122
    result = analyze_consolidation(bars, ConsolidationConfig())
    assert result["matched"] and result["status"] == "离开整理区" and not result["active"]


def test_first_escape_survives_terminal_failure_as_attempt(make_bars):
    bars = rising_then(make_bars, [116] * 12 + [145])
    result = analyze_consolidation(bars, ConsolidationConfig())
    assert result["matched"] and result["status"] == "上沿突破尝试"
    assert not result["active"]
    second = rising_then(make_bars, [116] * 12 + [145, 146])
    confirmed = analyze_consolidation(second, ConsolidationConfig())
    assert confirmed["matched"] and confirmed["status"] == "离开整理区"
    third = rising_then(make_bars, [116] * 12 + [145, 146, 147])
    assert not analyze_consolidation(third, ConsolidationConfig())["matched"]


def test_new_intraday_peak_counts_in_later_drawdown(make_bars):
    bars = rising_then(make_bars, [116] * 12 + [120, 80])
    bars.iloc[-2, bars.columns.get_loc("High")] = 140
    zone = track_zone(bars, 80, ConsolidationConfig())
    assert zone["ended"] == len(bars) - 1
    assert zone["end_reason"] == "回撤超过上限"


def test_regression_uses_every_close_and_zero_valid_range():
    cfg = ConsolidationConfig()
    assert terminal_window(np.array([100.0, 100.0, 100.0]), cfg)["passed"]
    assert not terminal_window(np.array([100.0, 150.0, 100.0]), cfg)["passed"]
    ascending = terminal_window(np.array([100.0, 104.0, 108.0, 112.0, 116.0]), cfg)
    assert ascending["drift"] > 6


@pytest.mark.parametrize(
    "updates",
    [{"min_days": 2}, {"max_days": 127}, {"min_days": 81}, {"range_max": float("nan")}, {"drawdown_max": 0}],
)
def test_bad_pattern_config(updates):
    with pytest.raises(ValueError):
        replace(ConsolidationConfig(), **updates)
