"""Unit and end-to-end tests for uptrend classification, RS ranking, and sector/industry scans.

Covers EMA50/EMA200 confirmed vs. early rules, 20-day slope checks, multi-period
return anchors, optional 52-week high and SPY filters, market-cap boundaries, and
orchestrated `scan()` runs for sector and industry scopes.
"""

from datetime import date, datetime, timezone

import numpy as np
import pandas as pd
import pytest

from backend.application.scanner import scan
from backend.domain.calendar import sessions
from backend.domain.market_lights import MARKET_TICKERS, QQQ_TICKER, SPY_TICKER
from backend.domain.models import ScanResult, UptrendConfig
from backend.domain.uptrend import (
    analyze_uptrend,
    evaluate_uptrends,
    market_period_starts,
    month_start,
    select_uptrend_candidates,
)


def test_uptrend_and_near_cross_are_the_only_candidate_groups(make_bars):
    up = np.linspace(20, 100, 300)
    early = np.r_[np.linspace(180, 70, 450), [70] * 20, np.linspace(70, 105, 40)]
    assert analyze_uptrend(make_bars(up))["group"] == "confirmed"
    assert analyze_uptrend(make_bars(np.r_[up, 70]))["group"] is None
    assert analyze_uptrend(make_bars(up[::-1]))["group"] is None
    candidate = analyze_uptrend(make_bars(early))
    assert candidate["group"] == "early"
    assert candidate["pending"] == ["EMA50 尚未上穿 EMA200"]
    too_early = analyze_uptrend(make_bars(np.r_[early[:-40], np.linspace(70, 98, 40)]))
    assert too_early["group"] is None


def test_slope_compares_20_complete_sessions(make_bars):
    bars = make_bars(np.geomspace(20, 100, 1008))
    values = analyze_uptrend(bars)
    ema = bars.Close.ewm(span=200, adjust=False).mean()
    assert values["ema200_change20_pct"] == pytest.approx(100 * (ema.iloc[-1] / ema.iloc[-21] - 1))


def test_early_accepts_flattening_ema200_without_calling_it_confirmed(make_bars):
    prices = np.r_[np.linspace(25, 100, 450), [100] * 100, [85] * 30, [110] * 4]
    values = analyze_uptrend(make_bars(prices))
    assert values["ema50"] > values["ema200"]
    assert -0.5 < values["ema200_change20_pct"] < 0
    assert values["group"] == "early"
    assert values["pending"] == ["EMA200 的20日斜率尚未转正"]


def test_six_month_anchor_resolves_weekend():
    assert month_start(date(2026, 9, 28), 6) == pd.Timestamp("2026-03-27")


def test_market_period_anchors_use_available_sessions():
    starts = market_period_starts(date(2026, 11, 27))
    assert starts["1d"] == pd.Timestamp("2026-11-25")
    assert starts["1w"] == pd.Timestamp("2026-11-20")
    assert starts["1y"] == pd.Timestamp("2025-11-26")


def test_missing_year_return_does_not_affect_shorter_ranks(make_bars, make_pool):
    as_of = date(2024, 12, 31)
    pool = make_pool(2).assign(snapshot_date=as_of.isoformat())
    recent = make_bars(np.geomspace(35, 100, 252))
    older = make_bars(np.geomspace(32, 100, 260))
    spy = make_bars([100] * 252)
    for bars in (recent, older, spy):
        bars.index = pd.to_datetime(sessions(as_of, len(bars)))
    pool["listing_date"] = [recent.index[0].date().isoformat(), older.index[0].date().isoformat()]
    result = ScanResult(as_of, UptrendConfig())
    candidates = select_uptrend_candidates(pool, result)
    evaluate_uptrends(candidates, {pool.ticker[0]: recent, pool.ticker[1]: older, SPY_TICKER: spy}, result)
    by_ticker = {row["ticker"]: row for row in result.stocks}
    assert result.complete and len(by_ticker) == 2
    assert by_ticker[pool.ticker[0]]["ranks"]["1d"] in (1, 2)
    assert "1y" not in by_ticker[pool.ticker[0]]["ranks"]
    assert by_ticker[pool.ticker[1]]["ranks"]["1y"] == 1


@pytest.mark.parametrize(
    "near_high,spy,expected",
    [
        (False, True, ["NASDAQ:T0000", "NASDAQ:T0001"]),
        (True, True, ["NASDAQ:T0000"]),
        (True, False, ["NASDAQ:T0000", "NASDAQ:T0002"]),
    ],
)
def test_optional_filters_and_rs_reference_pool(as_of, make_bars, make_pool, near_high, spy, expected):
    pool = make_pool(5)
    pool["listing_date"] = sessions(as_of, 252)[0].isoformat()
    bars = make_bars(np.linspace(85, 130, 252))
    bars.loc[:, "Low"] = 100.0
    bars.Close = np.linspace(100, 130, 252)
    bars.High = bars.Close + 1
    bars.loc[bars.index[8], "High"] = 130 / 0.75
    too_far = bars.copy()
    too_far.loc[bars.index[8], "High"] += 0.01
    too_little = bars.copy()
    too_little.Close = np.linspace(101, 130, 252)
    too_little.Low = 100.01
    index = np.linspace(80, 100, 252)
    # A stock matching SPY's exact return should be excluded by the strict outperform check.
    pool["close"] = [130, 130, 100, 130, 80]
    equal = make_bars(index)
    equal.loc[equal.index[0], "Low"] = 75.0
    histories = dict(zip(pool.ticker, [bars, too_far, equal, too_little, make_bars(index[::-1])]))
    histories[SPY_TICKER] = make_bars(index)
    result = ScanResult(as_of, UptrendConfig(near_high_enabled=near_high, outperform_spy=spy))
    candidates = select_uptrend_candidates(pool, result)
    evaluate_uptrends(candidates, histories, result)
    assert result.complete
    assert {"step": "符合所选趋势类型", "remaining": 4} in result.stages
    assert [row["ticker"] for row in result.stocks] == expected
    assert result.metadata["rs_reference_count"] == 5
    assert result.stocks[0]["rs_score"] == 87
    for period, start in market_period_starts(as_of).items():
        assert result.stocks[0]["ranks"][period] == 1
        assert result.stocks[0]["returns_pct"][period] == pytest.approx(
            100 * (130 / bars.Close.loc[start] - 1)
        )


def test_market_cap_filter_keeps_boundary_and_reports_missing(as_of, make_pool):
    pool = make_pool(3).assign(market_cap_basic=[1e9, 999e6, np.nan])
    result = ScanResult(as_of, UptrendConfig(min_market_cap_usd=1e9))
    chosen = select_uptrend_candidates(pool, result)
    assert chosen.ticker.tolist() == ["NASDAQ:T0000"]
    assert result.issues[0]["ticker"] == "NASDAQ:T0002"
    assert not result.complete


def test_missing_spy_marks_partial_but_keeps_history_coverage(as_of, make_pool, make_bars):
    for enabled in (True, False):
        pool = make_pool(1)
        pool["listing_date"] = sessions(as_of, 252)[0].isoformat()
        result = ScanResult(as_of, UptrendConfig(outperform_spy=enabled))
        chosen = select_uptrend_candidates(pool, result)
        evaluate_uptrends(chosen, {pool.ticker[0]: make_bars(np.linspace(30, 100, 252))}, result)
        assert not result.complete and result.metadata["history_covered"] == 1
        assert len(result.stocks) == int(not enabled)
        if result.stocks:
            assert result.stocks[0]["rs_score"] == 50 and result.stocks[0]["excess_spy_pct"] is None


def test_sector_scan_includes_spy_but_excludes_other_sectors(tmp_path, as_of, make_pool, make_bars):
    pool = make_pool(3)
    pool.loc[0, "listing_date"] = as_of.isoformat()
    dates = datetime(2026, 10, 30, 21, tzinfo=timezone.utc)

    class Snapshot:
        def fetch(self, window, *_):
            assert window.as_of == as_of
            return pool, {}

    class Sector:
        def fetch(self, snapshot, sector, *_):
            assert sector == "energy"
            return snapshot.assign(sector_key=["energy", "technology", "energy"]), {}

    class History:
        def fetch(self, candidates, *_):
            assert candidates.ticker.tolist() == [*MARKET_TICKERS, "NASDAQ:T0002"]
            return (
                {
                    SPY_TICKER: make_bars([100] * 252),
                    QQQ_TICKER: make_bars(np.linspace(50, 100, 252)),
                    "NASDAQ:T0002": make_bars(np.geomspace(10, 100, 1008)),
                },
                [],
                {},
            )

    scan_result = scan(
        UptrendConfig(sector="energy"),
        cache_dir=tmp_path,
        now=dates,
        snapshot_provider=Snapshot(),
        history_provider=History(),
        sector_provider=Sector(),
    )
    assert scan_result.complete and len(scan_result.stocks) == 1
    assert scan_result.issues == [
        {"ticker": "NASDAQ:T0000", "reason": "上市历史不足252个交易日", "fatal": False},
    ]
    assert scan_result.stocks[0]["sector_key"] == "energy"
    assert scan_result.metadata["market_lights"]["light"] == "yellow"
    assert scan_result.metadata["market_lights"]["indexes"]["QQQ"]["light"] == "green"


def test_industry_scan_excludes_small_cap_from_candidates_and_summary(tmp_path, as_of, make_pool, make_bars):
    pool = make_pool(4).assign(
        industry=["Semiconductors", "Semiconductors", "Semiconductors", "Biotechnology"],
        market_cap_basic=[20e9, 5e9, 4.999e9, 20e9],
    )
    stock = make_bars(np.geomspace(10, 100, 1008))
    recent = make_bars([80, 100])

    class Snapshot:
        def fetch(self, *_):
            return pool, {}

    class History:
        def fetch(self, requested, *_):
            assert requested.ticker.tolist() == [*MARKET_TICKERS, "NASDAQ:T0000", "NASDAQ:T0001"]
            return (
                {
                    SPY_TICKER: make_bars([100] * 252),
                    QQQ_TICKER: make_bars([100] * 252),
                    "NASDAQ:T0000": stock,
                    "NASDAQ:T0001": recent,
                },
                [],
                {},
            )

    result = scan(
        UptrendConfig(industry="Semiconductors", min_market_cap_usd=1e9),
        cache_dir=tmp_path,
        now=datetime(2026, 10, 30, 21, tzinfo=timezone.utc),
        snapshot_provider=Snapshot(),
        history_provider=History(),
    )
    assert result.complete
    assert [row["ticker"] for row in result.stocks] == ["NASDAQ:T0000"]
    performance = result.metadata["industry_performance"]
    assert performance["members"] == 2
    assert performance["periods"]["1天"]["count"] == 2
    expected_day = (100 * (100 / stock.Close.iloc[-2] - 1) + 25) / 2
    assert performance["periods"]["1天"]["return_pct"] == pytest.approx(expected_day)
    for label, months in (("1个月", 1), ("3个月", 3)):
        assert performance["periods"][label]["count"] == 1
        assert performance["periods"][label]["return_pct"] == pytest.approx(
            100 * (100 / stock.Close.loc[month_start(as_of, months)] - 1)
        )
