"""Unit tests for the SPY/QQQ broad-market traffic-light state machine.

Covers the 5-day heavy-volume distribution threshold (green -> yellow), the 4-day
consecutive-gain recovery hysteresis (red -> yellow -> green), and weakest-index
aggregation across SPY and QQQ.
"""

import numpy as np

from backend.domain.market_lights import QQQ_TICKER, SPY_TICKER, index_light, market_lights


def test_fifth_heavy_down_day_turns_green_to_yellow(make_bars):
    closes = np.r_[np.linspace(50, 100, 70), [120, 119, 122, 121, 124, 123, 126, 125, 128, 127]]
    bars = make_bars(closes)
    bars.loc[:, "Volume"] = 100 + (bars.Close.diff() < 0).astype(int)
    four = index_light(bars.iloc[:-1])
    five = index_light(bars)
    assert (four["heavy_down_days"], four["light"]) == (4, "green")
    assert (five["heavy_down_days"], five["light"]) == (5, "yellow")


def test_red_recovery_requires_four_consecutive_gains_and_goes_through_yellow(make_bars):
    bars = make_bars(np.r_[np.linspace(100, 70, 65), 105, 106, 105, 107, 108, 109, 110, 111])
    states = [index_light(bars.iloc[:end]) for end in range(65, len(bars) + 1)]
    assert [state["light"] for state in states] == [
        "red",
        "red",
        "red",
        "red",
        "red",
        "red",
        "red",
        "yellow",
        "green",
    ]
    assert [state["rebound_days"] for state in states[:7]] == [0, 1, 2, 0, 1, 2, 3]


def test_market_light_uses_weaker_index_and_requires_both(as_of, make_bars):
    histories = {
        SPY_TICKER: make_bars(np.linspace(50, 100, 100)),
        QQQ_TICKER: make_bars(np.linspace(100, 50, 100)),
    }
    assert market_lights(histories, as_of)["light"] == "red"
    del histories[QQQ_TICKER]
    assert market_lights(histories, as_of)["light"] is None
