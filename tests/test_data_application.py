"""Unit tests for data providers, SQLite caching, gap repair, and result persistence."""

from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

from backend.application.scanner import last_result
from backend.data.cache import Cache
from backend.data.providers import (
    BARS_VERSION,
    SNAPSHOT_VERSION,
    TradingViewProvider,
    YahooHistoryProvider,
    YahooSectorProvider,
    allowed_security,
    collect_pages,
    frame_dump,
)
from backend.domain.calendar import schedule
from backend.domain.models import DataProblem, ScanResult, UptrendConfig


def test_pagination_range_end_and_duplicates():
    seen = []

    def fetch(start, end):
        seen.append((start, end))
        return 5, pd.DataFrame({"ticker": [f"X:{i}" for i in range(start, min(end, 5))]})

    assert len(collect_pages(fetch, page_size=2)) == 5
    assert seen == [(0, 2), (2, 4), (4, 6)]
    with pytest.raises(DataProblem, match="重复"):
        collect_pages(lambda start, end: (2, pd.DataFrame({"ticker": ["X:A", "X:A"]})))
    with pytest.raises(DataProblem, match="提前结束"):
        collect_pages(lambda start, end: (1, pd.DataFrame()))


@pytest.mark.parametrize(
    "kind,specs,ok",
    [
        ("stock", ["common"], True),
        ("dr", [], True),
        ("fund", [], False),
        ("stock", ["preferred"], False),
        ("stock", ["common", "warrant"], False),
    ],
)
def test_security_pool(kind, specs, ok):
    assert allowed_security({"type": kind, "typespecs": specs}) is ok


def test_intraday_cannot_fetch_or_fake_snapshot(tmp_path, as_of, make_pool):
    cache = Cache(tmp_path)
    provider = TradingViewProvider(cache)
    window = SimpleNamespace(as_of=as_of, can_refresh=False)
    with pytest.raises(DataProblem, match="没有"):
        provider.fetch(window, lambda *a: None, force=True)
    cache.put(f"{SNAPSHOT_VERSION}:{as_of}", frame_dump(make_pool(1)))
    frame, meta = provider.fetch(window, lambda *a: None, force=True)
    assert len(frame) == 1 and meta["snapshot_calls"] == 0


def test_benchmark_fetches_verifies_date_and_caches(tmp_path, as_of, monkeypatch):
    cache = Cache(tmp_path)
    provider = TradingViewProvider(cache)
    calls = []
    ts = int(pd.Timestamp(as_of, tz="America/New_York").timestamp()) + 36000

    def fake_row(ticker):
        calls.append(ticker)
        return 1, pd.DataFrame(
            [
                {
                    "ticker": ticker,
                    "name": "SPY",
                    "time": ts,
                    "close": 600.0,
                    "change": 1.25,
                    "Perf.W": 2.5,
                    "Perf.1M": -1.0,
                    "Perf.3M": 4.0,
                    "Perf.6M": None,
                }
            ]
        )

    monkeypatch.setattr(provider, "fetch_benchmark_row", fake_row)
    intraday = SimpleNamespace(as_of=as_of, can_refresh=False)
    assert provider.fetch_benchmark(intraday) == {"1d": None, "1w": None, "1m": None, "3m": None, "6m": None}
    assert calls == []

    ready = SimpleNamespace(as_of=as_of, can_refresh=True)
    first = provider.fetch_benchmark(ready)
    assert first == {"1d": 1.25, "1w": 2.5, "1m": -1.0, "3m": 4.0, "6m": None}
    assert len(calls) == 1
    assert provider.fetch_benchmark(intraday) == first
    assert len(calls) == 1


def test_json_rejects_nonfinite_and_rule_versions(tmp_path, as_of):
    with pytest.raises(ValueError):
        Cache(tmp_path).put("nan", {"value": np.nan})
    payload = ScanResult(as_of, UptrendConfig()).payload()
    payload["version"] = "old"
    with pytest.raises(ValueError, match="其他规则"):
        ScanResult.from_payload(payload)


def test_histories_share_success_cache(tmp_path, as_of, make_bars, make_pool, monkeypatch):
    provider = YahooHistoryProvider(Cache(tmp_path))
    calls = []

    def download(symbols, start, end, interval="1d"):
        calls.append(symbols)
        return make_bars(count=320)

    monkeypatch.setattr(provider, "download", download)
    histories, issues, stats = provider.fetch(make_pool(1), as_of, lambda *a: None)
    assert len(histories) == 1 and not issues and stats["downloaded"] == 1
    _, _, stats = provider.fetch(make_pool(1), as_of, lambda *a: None)
    assert stats["cached"] == 1 and len(calls) == 1
    assert provider.cache.get(f"{BARS_VERSION}:{as_of}:NASDAQ:T0000")


def test_only_empty_symbol_retries(tmp_path, as_of, make_bars, make_pool, monkeypatch):
    provider = YahooHistoryProvider(Cache(tmp_path))
    monkeypatch.setattr("backend.data.providers.time.sleep", lambda seconds: None)
    calls = []
    full = make_bars(count=320)

    def download(symbols, *args):
        calls.append(symbols)
        if isinstance(symbols, list):
            return pd.concat({"T0000": full, "T0001": full * np.nan}, axis=1)
        return full * np.nan

    monkeypatch.setattr(provider, "download", download)
    histories, issues, stats = provider.fetch(make_pool(2), as_of, lambda *args: None)
    assert list(histories) == ["NASDAQ:T0000"]
    assert calls == [["T0000", "T0001"], "T0001", "T0001"]
    assert len(issues) == 1 and issues[0]["fatal"]
    _, _, stats = provider.fetch(make_pool(2), as_of, lambda *args: None)
    assert stats["cached"] == 1 and len(calls) == 3


def test_none_batch_response_has_clear_reason(tmp_path, as_of, make_pool, monkeypatch):
    provider = YahooHistoryProvider(Cache(tmp_path))
    monkeypatch.setattr("backend.data.providers.time.sleep", lambda seconds: None)
    monkeypatch.setattr(provider, "download", lambda *args: None)
    histories, issues, stats = provider.fetch(make_pool(1), as_of, lambda *args: None)
    assert not histories and stats["calls"] == 3
    assert "Yahoo批量下载为空" in issues[0]["reason"]


def test_complete_30min_gap_reconstruction(tmp_path, as_of, make_bars, monkeypatch):
    provider = YahooHistoryProvider(Cache(tmp_path))
    bars = make_bars(count=320)
    missing = bars.index[-3].date()
    bars = bars.drop(pd.Timestamp(missing))
    market = schedule(missing, missing).iloc[0]
    index = pd.date_range(market.market_open, market.market_close, freq="30min", inclusive="left")
    intraday = pd.DataFrame({"High": 100.0, "Low": 98.0, "Close": 99.0, "Volume": 1000}, index=index)
    monkeypatch.setattr(provider, "download", lambda *a: intraday)
    repaired, days = provider.repair_recent_gaps(bars, "AAPL", as_of)
    assert days == [missing.isoformat()]
    assert repaired.loc[pd.Timestamp(missing), "Volume"] == 13_000
    monkeypatch.setattr(provider, "download", lambda *a: intraday.iloc[:-1])
    _, days = provider.repair_recent_gaps(bars, "AAPL", as_of)
    assert not days  # Missing even one 30m bar must not synthesize a partial-volume daily bar.


def test_sector_provider_paginates_caches_matches_share_classes(tmp_path, as_of, make_pool, monkeypatch):
    provider = YahooSectorProvider(Cache(tmp_path))
    pool = make_pool(2)
    pool.loc[0, "ticker"] = "NYSE:BRK.B"
    symbols = ["BRK-B"] + [f"OTHER{i}" for i in range(250)]
    calls = []

    def page(sector, start, size):
        calls.append((sector, start, size))
        return {
            "total": 251,
            "start": start,
            "quotes": [{"symbol": x} for x in symbols[start : start + size]],
        }

    monkeypatch.setattr(provider, "fetch_page", page)
    data, meta = provider.fetch(pool, "financial-services", as_of, lambda *args: None)
    assert calls == [("financial-services", 0, 250), ("financial-services", 250, 250)]
    assert data.sector_key.tolist() == ["financial-services", None]
    assert "sector_key" not in pool  # Must not mutate the shared whole-market snapshot.
    assert meta["sector_universe_count"] == 1 and not meta["sector_members_cached"]
    _, meta = provider.fetch(pool, "financial-services", as_of, lambda *args: None)
    assert meta["sector_members_cached"] and len(calls) == 2
    provider.fetch(pool, "financial-services", as_of, lambda *args: None, force=True)
    assert len(calls) == 4


@pytest.mark.parametrize("failure", ["duplicate", "truncated", "changed", "offset", "missing"])
def test_sector_provider_rejects_incomplete_membership(tmp_path, as_of, make_pool, monkeypatch, failure):
    provider = YahooSectorProvider(Cache(tmp_path))

    def page(sector, start, size):
        quotes = [{"symbol": f"T{i:04d}"} for i in range(start, min(start + size, 251))]
        total, offset = 251, start
        if start:
            if failure == "duplicate":
                quotes = [{"symbol": "T0000"}]
            elif failure == "truncated":
                quotes = []
            elif failure == "changed":
                total = 252
            elif failure == "offset":
                offset = 0
            else:
                quotes = [{}]
        return {"total": total, "start": offset, "quotes": quotes}

    monkeypatch.setattr(provider, "fetch_page", page)
    with pytest.raises(DataProblem, match="板块分类"):
        provider.fetch(make_pool(1), "technology", as_of, lambda *args: None)
    assert provider.cache.get(f"sector-members-v1:{as_of}:technology") is None


def test_results_are_isolated_and_partial_keeps_complete(tmp_path, as_of):
    cache = Cache(tmp_path)
    market = ScanResult(as_of, UptrendConfig(), stocks=[{"ticker": "NASDAQ:A"}])
    sector = ScanResult(as_of, UptrendConfig(sector="energy", near_high_enabled=True))
    partial = ScanResult(as_of, UptrendConfig(outperform_spy=False), issues=[{"fatal": True}])
    for result in (market, sector, partial):
        cache.save_result(result)
    assert not last_result(cache_dir=tmp_path).complete
    assert last_result(cache_dir=tmp_path, complete_only=True).stocks == market.stocks
    assert last_result(cache_dir=tmp_path, sector="energy").config == sector.config


def test_saved_candidates_load_with_current_result_fields(tmp_path, as_of):
    result = ScanResult(as_of, UptrendConfig())
    payload = result.payload()
    payload.update(
        version="uptrend-2026-11-25-v1",
        stocks=[{"ticker": "NASDAQ:A", "phase": "base", "group": "early", "rs_score": 83}],
        stages=[
            {"step": "四阶段已判定", "remaining": 2},
            {"step": "阶段符合所选候选类型", "remaining": 1},
        ],
        metadata={"phase_counts": {"base": 1, "downtrend": 1}, "group_counts": {"early": 1}},
    )
    Cache(tmp_path).put("result:uptrend:market:attempt", payload)
    loaded = last_result(cache_dir=tmp_path)
    assert loaded.stocks == [{"ticker": "NASDAQ:A", "group": "early", "rs_score": 83}]
    assert loaded.stages == [
        {"step": "日线已核验", "remaining": 2},
        {"step": "符合所选趋势类型", "remaining": 1},
    ]
    assert loaded.metadata == {"group_counts": {"early": 1}}
