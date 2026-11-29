"""Unit tests for OHLCV bar normalization and the NYSE trading-session calendar.

Verifies no-lookahead clipping to 1,008 sessions, rejection of gaps/NaNs/bad prices,
30-minute post-close readiness buffers, weekends, holidays, early closes, and timezone checks.
"""

from datetime import date, datetime, timezone

import pandas as pd
import pytest

from backend.domain.calendar import market_window
from backend.domain.metrics import analyze_volume_health, normalize_bars
from backend.domain.models import DataProblem


def test_no_lookahead_and_stable_history_window(make_bars, as_of):
    bars = make_bars(count=1020)
    expected = bars.tail(1008)
    pd.testing.assert_frame_equal(normalize_bars(bars, as_of), expected)
    future = bars.tail(1).copy()
    future.index = pd.to_datetime(["2026-11-02"])
    future.Close = 99999
    pd.testing.assert_frame_equal(normalize_bars(pd.concat([bars, future]), as_of), expected)


@pytest.mark.parametrize("problem", ["gap", "missing_last", "nan", "negative", "bad_hilo"])
def test_invalid_history(make_bars, as_of, problem):
    bars = make_bars()
    if problem == "gap":
        bars = bars.drop(bars.index[10])
    elif problem == "missing_last":
        bars = bars.iloc[:-1]
    elif problem == "nan":
        bars.iloc[5, 0] = float("nan")
    elif problem == "negative":
        bars.iloc[5, 2] = -1
    else:
        bars.iloc[5, 0] = 1
    with pytest.raises(DataProblem):
        normalize_bars(bars, as_of)


def test_under_twenty_expected(make_bars, as_of):
    with pytest.raises(DataProblem) as error:
        normalize_bars(make_bars(count=19), as_of)
    assert error.value.expected


@pytest.mark.parametrize(
    "timestamp,as_of,refresh",
    [
        ("2026-10-30T19:00:00+00:00", date(2026, 10, 29), False),
        ("2026-10-30T20:29:59+00:00", date(2026, 10, 29), False),
        ("2026-10-30T20:30:00+00:00", date(2026, 10, 30), True),
        ("2026-11-01T00:00:00+00:00", date(2026, 10, 30), True),
        ("2026-11-27T18:29:00+00:00", date(2026, 11, 25), False),
        ("2026-11-27T18:30:00+00:00", date(2026, 11, 27), True),
    ],
)
def test_buffer_weekend_holiday_early_close(timestamp, as_of, refresh):
    window = market_window(datetime.fromisoformat(timestamp))
    assert window.as_of == as_of
    assert window.can_refresh is refresh


def test_naive_clock_rejected():
    with pytest.raises(ValueError):
        market_window(datetime(2026, 10, 30))
    assert market_window(datetime(2026, 10, 30, 21, tzinfo=timezone.utc)).can_refresh


def test_volume_health_up_down_ratio_and_healthy_status(make_bars):
    # 40 baseline bars + 20 evaluation bars: 12 up days (1.2M vol), 8 down days (0.8M vol)
    closes = [100.0] * 40
    volumes = [1_000_000.0] * 40
    price = 100.0
    for day in range(20):
        if day < 12:
            price += 1.0
            vol = 1_200_000.0
        else:
            price -= 0.5
            vol = 800_000.0
        closes.append(price)
        volumes.append(vol)
    bars = make_bars(closes)
    bars["Volume"] = volumes
    health = analyze_volume_health(bars)
    assert health is not None
    assert health["up_down_volume_ratio"] == pytest.approx((12 * 1.2) / (8 * 0.8))
    assert health["heavy_down_days_20d"] == 0
    assert health["heavy_down_days_10d"] == 0
    assert health["volume_status"] == "healthy"
    assert health["volume_ratio"] == pytest.approx(800_000.0 / (sum(volumes[-21:-1]) / 20))


def test_volume_health_flags_distribution_on_5_in_20_or_3_in_10(make_bars):
    def build(heavy_down_offsets):
        # Offsets are 0..19 within the trailing 20 sessions (0 = oldest of 20, 19 = latest).
        closes = [100.0] * 40
        volumes = [1_000_000.0] * 40
        price = 100.0
        for offset in range(20):
            if offset in heavy_down_offsets:
                price -= 1.0
                vol = 3_000_000.0  # Well above 150% of rolling 20-day avg even after prior spikes.
            else:
                price += 0.5
                vol = 1_000_000.0
            closes.append(price)
            volumes.append(vol)
        bars = make_bars(closes)
        bars["Volume"] = volumes
        return analyze_volume_health(bars)

    # 4 heavy down days in 20d (only 2 in last 10d) -> still healthy
    healthy = build({0, 2, 11, 15})
    assert healthy["heavy_down_days_20d"] == 4
    assert healthy["heavy_down_days_10d"] == 2
    assert healthy["volume_status"] == "healthy"

    # 5 heavy down days in 20d (only 2 in last 10d) -> warning via 20d >= 5 rule
    warn_20 = build({0, 2, 4, 11, 15})
    assert warn_20["heavy_down_days_20d"] == 5
    assert warn_20["heavy_down_days_10d"] == 2
    assert warn_20["volume_status"] == "warning"

    # 3 heavy down days in last 10d (total 3 in 20d) -> warning via 10d >= 3 rule
    warn_10 = build({10, 14, 19})
    assert warn_10["heavy_down_days_20d"] == 3
    assert warn_10["heavy_down_days_10d"] == 3
    assert warn_10["volume_status"] == "warning"

    # Heavy volume on UP days must not trigger distribution warning
    bars = make_bars([100.0 + i for i in range(60)])
    bars.iloc[-5:, bars.columns.get_loc("Volume")] = 3_000_000.0
    up_only = analyze_volume_health(bars)
    assert up_only["heavy_down_days_20d"] == 0
    assert up_only["up_down_volume_ratio"] is None
    assert up_only["volume_status"] == "healthy"

    # Fewer than 21 sessions -> None
    assert analyze_volume_health(make_bars(count=20)) is None
