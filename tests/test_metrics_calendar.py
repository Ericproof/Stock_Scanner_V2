from datetime import date, datetime, timezone

import numpy as np
import pandas as pd
import pytest

from stock_scanner.domain.calendar import market_window
from stock_scanner.domain.metrics import calculate_metrics, normalize_bars
from stock_scanner.domain.models import DataProblem


def test_twenty_days_sufficient_and_formula(make_bars, as_of):
    bars = make_bars([100] * 20)
    bars.High = 101.75
    bars.Low = 98.25
    bars.Volume = 600_000
    metrics = calculate_metrics(normalize_bars(bars, as_of))
    assert metrics["adr20"] == 3.5
    assert metrics["dollar_volume20"] == 60_000_000
    assert metrics["ema20"] == 100
    assert metrics["ema50"] is None
    assert metrics["volume_ratio"] is None


def test_liquidity_is_average_not_every_day(make_bars, as_of):
    bars = make_bars([100] * 20)
    bars.Volume = 1_000_000
    bars.iloc[-1, bars.columns.get_loc("Volume")] = 10
    metrics = calculate_metrics(normalize_bars(bars, as_of))
    assert metrics["dollar_volume20"] > 50_000_000


def test_no_lookahead_and_stable_history_window(make_bars, as_of):
    bars = make_bars(count=350)
    expected = calculate_metrics(normalize_bars(bars, as_of))
    short = bars.tail(320)
    assert calculate_metrics(normalize_bars(short, as_of)) == expected
    future = bars.tail(1).copy()
    future.index = pd.to_datetime(["2026-11-02"])
    future.Close = 99999
    assert calculate_metrics(normalize_bars(pd.concat([bars, future]), as_of)) == expected
    assert expected["history_days"] == 320
    assert expected["ema20"] == pytest.approx(short.Close.ewm(span=20, adjust=False).mean().iloc[-1])


@pytest.mark.parametrize("problem", ["gap", "missing_last", "nan", "negative", "bad_hilo"])
def test_invalid_history(make_bars, as_of, problem):
    bars = make_bars()
    if problem == "gap":
        bars = bars.drop(bars.index[10])
    elif problem == "missing_last":
        bars = bars.iloc[:-1]
    elif problem == "nan":
        bars.iloc[5, 0] = np.nan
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
