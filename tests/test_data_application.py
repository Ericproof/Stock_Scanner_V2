"""Unit tests for data providers, SQLite caching, gap repair, and result persistence."""

from datetime import date, datetime, timezone
from time import monotonic, sleep
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient

from backend.api.main import create_app
from backend.application.industry_rankings import load_industry_rankings
from backend.application.scanner import last_result
from backend.application.snapshot_sync import SnapshotSyncWorker
from backend.data.cache import CLEANUP_META_KEY, Cache, cache_retention_days, cleanup_interval_days
from backend.data.providers import (
    BARS_VERSION,
    BENCHMARK_VERSION,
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


def test_cache_cleanup_keeps_recent_five_days_results_and_compacts(tmp_path):
    cache = Cache(tmp_path)
    now = datetime(2026, 11, 29, 12, 0, tzinfo=timezone.utc).timestamp()
    day_seconds = 86_400.0
    keep_day = date(2026, 11, 27)
    recent_day = date(2026, 11, 25)
    old_day = date(2026, 11, 23)
    big_payload = "x" * 200_000

    cache.put_many(
        {
            f"{SNAPSHOT_VERSION}:{keep_day}": {"ok": True},
            f"{BENCHMARK_VERSION}:{keep_day}:AMEX:SPY": {"1d": 1.0},
            f"{BARS_VERSION}:{keep_day}:NASDAQ:AAPL": {"bars": 1},
            f"sector-members-v1:{keep_day}:technology": {"symbols": ["AAPL"]},
            f"{BARS_VERSION}:{recent_day}:NASDAQ:MSFT": {"bars": 2},
            f"failed:{BARS_VERSION}:{keep_day}:NASDAQ:OLD_FAIL": "expired cooldown",
            f"failed:{BARS_VERSION}:{keep_day}:NASDAQ:FRESH_FAIL": "active cooldown",
            f"{SNAPSHOT_VERSION}:{old_day}": big_payload,
            f"{BARS_VERSION}:{old_day}:NASDAQ:AAPL": big_payload,
            f"bars-320-v1:{old_day}:NYSE:OLD": big_payload,
            f"sector-members-v1:{old_day}:technology": big_payload,
            "result:uptrend:market:attempt": {"version": "uptrend-2026-11-26-v1"},
            "result:uptrend:market:complete": {"version": "uptrend-2026-11-26-v1"},
        }
    )
    # Set realistic `written` timestamps so both timestamp-based and date-based retention are verified.
    with cache.connect() as conn:
        conn.execute("UPDATE entries SET written = ?", (now - 1 * day_seconds,))
        conn.execute(
            "UPDATE entries SET written = ? WHERE key LIKE ?",
            (now - 4 * day_seconds, f"%:{recent_day}:%"),
        )
        conn.execute(
            "UPDATE entries SET written = ? WHERE key LIKE ? OR key LIKE ?",
            (now - 6 * day_seconds, f"%:{old_day}", f"%:{old_day}:%"),
        )
        conn.execute(
            "UPDATE entries SET written = ? WHERE key = ?",
            (now - 600, f"failed:{BARS_VERSION}:{keep_day}:NASDAQ:OLD_FAIL"),
        )
        conn.execute(
            "UPDATE entries SET written = ? WHERE key = ?",
            (now - 60, f"failed:{BARS_VERSION}:{keep_day}:NASDAQ:FRESH_FAIL"),
        )
        conn.execute("UPDATE entries SET written = ? WHERE key LIKE 'result:%'", (now - 30 * day_seconds,))

    size_before = cache.database.stat().st_size

    outcome = cache.cleanup(retention_days=5, keep_as_of=keep_day, now=now)
    size_after = cache.database.stat().st_size

    assert outcome == {"deleted": 5, "vacuumed": True, "cleaned_at": now}
    assert size_after < size_before
    # Entries within the last 5 days, active cooldowns, persisted results, and metadata must survive.
    assert cache.get(f"{SNAPSHOT_VERSION}:{keep_day}") == {"ok": True}
    assert cache.get(f"{BENCHMARK_VERSION}:{keep_day}:AMEX:SPY") == {"1d": 1.0}
    assert cache.get(f"{BARS_VERSION}:{keep_day}:NASDAQ:AAPL") == {"bars": 1}
    assert cache.get(f"sector-members-v1:{keep_day}:technology") == {"symbols": ["AAPL"]}
    assert cache.get(f"{BARS_VERSION}:{recent_day}:NASDAQ:MSFT") == {"bars": 2}
    assert cache.get(f"failed:{BARS_VERSION}:{keep_day}:NASDAQ:FRESH_FAIL") == "active cooldown"
    assert cache.get("result:uptrend:market:attempt") is not None
    assert cache.get("result:uptrend:market:complete") is not None
    assert cache.get(CLEANUP_META_KEY) == now
    # Entries older than 5 days, legacy keys, and expired failure cooldowns must be removed.
    assert cache.get(f"{SNAPSHOT_VERSION}:{old_day}") is None
    assert cache.get(f"{BARS_VERSION}:{old_day}:NASDAQ:AAPL") is None
    assert cache.get(f"bars-320-v1:{old_day}:NYSE:OLD") is None
    assert cache.get(f"sector-members-v1:{old_day}:technology") is None
    assert cache.get(f"failed:{BARS_VERSION}:{keep_day}:NASDAQ:OLD_FAIL") is None


def test_cache_cleanup_if_due_runs_every_five_days(tmp_path, monkeypatch):
    monkeypatch.delenv("STOCK_SCANNER_CACHE_CLEANUP_DAYS", raising=False)
    monkeypatch.delenv("STOCK_SCANNER_CACHE_RETENTION_DAYS", raising=False)
    assert cleanup_interval_days() == 5.0
    assert cache_retention_days() == 5.0

    cache = Cache(tmp_path)
    t0 = datetime(2026, 11, 20, 12, 0, tzinfo=timezone.utc).timestamp()
    day_seconds = 86_400.0
    cache.put(f"{BARS_VERSION}:2026-11-10:NASDAQ:OLD", {"v": 1})
    cache.put(f"{BARS_VERSION}:2026-11-18:NASDAQ:RECENT", {"v": 2})
    with cache.connect() as conn:
        conn.execute(
            "UPDATE entries SET written = ? WHERE key = ?",
            (t0 - 10 * day_seconds, f"{BARS_VERSION}:2026-11-10:NASDAQ:OLD"),
        )
        conn.execute(
            "UPDATE entries SET written = ? WHERE key = ?",
            (t0 - 2 * day_seconds, f"{BARS_VERSION}:2026-11-18:NASDAQ:RECENT"),
        )

    first = cache.cleanup_if_due(keep_as_of=date(2026, 11, 20), now=t0)
    assert first is not None and first["deleted"] == 1
    assert cache.get(f"{BARS_VERSION}:2026-11-10:NASDAQ:OLD") is None
    assert cache.get(f"{BARS_VERSION}:2026-11-18:NASDAQ:RECENT") == {"v": 2}
    assert cache.next_cleanup_delay(now=t0 + 2 * day_seconds) == pytest.approx(3 * day_seconds)

    # Before 5 days elapse, cleanup does not run even after the Nov 18 entry ages past 5 days.
    assert cache.cleanup_if_due(keep_as_of=date(2026, 11, 25), now=t0 + 4.9 * day_seconds) is None
    assert cache.get(f"{BARS_VERSION}:2026-11-18:NASDAQ:RECENT") == {"v": 2}

    # Once 5 days elapse, cleanup runs again and prunes entries now older than 5 days.
    second = cache.cleanup_if_due(keep_as_of=date(2026, 11, 25), now=t0 + 5.0 * day_seconds)
    assert second is not None and second["deleted"] == 1
    assert cache.get(f"{BARS_VERSION}:2026-11-18:NASDAQ:RECENT") is None

    # Setting interval <= 0 disables automatic cleanup.
    monkeypatch.setenv("STOCK_SCANNER_CACHE_CLEANUP_DAYS", "0")
    assert cache.next_cleanup_delay(now=t0 + 30 * day_seconds) is None
    assert cache.cleanup_if_due(keep_as_of=date(2026, 11, 25), now=t0 + 30 * day_seconds) is None


def test_app_lifespan_runs_background_cache_cleanup(tmp_path):
    cache = Cache(tmp_path)
    cache.put(f"{BARS_VERSION}:2020-01-02:NASDAQ:STALE", {"old": True})
    cache.put("result:uptrend:market:attempt", {"keep": True})

    app = create_app(tmp_path, cache_dir=tmp_path, cleanup_interval_days=5, cache_retention_days=5)
    with TestClient(app):
        deadline = monotonic() + 3
        while monotonic() < deadline:
            if cache.get(CLEANUP_META_KEY) is not None:
                break
            sleep(0.02)
    assert cache.get(CLEANUP_META_KEY) is not None
    assert cache.get(f"{BARS_VERSION}:2020-01-02:NASDAQ:STALE") is None
    assert cache.get("result:uptrend:market:attempt") == {"keep": True}


def test_intraday_falls_back_to_latest_cached_snapshot_and_benchmark(tmp_path):
    cache = Cache(tmp_path)
    earlier = date(2026, 12, 14)
    target = date(2026, 12, 16)
    pool = pd.DataFrame(
        [
            {
                "ticker": "NASDAQ:NVDA",
                "close": 140.0,
                "snapshot_date": earlier.isoformat(),
                "listing_date": "2010-01-01",
                "sector": "Electronic Technology",
                "industry": "Semiconductors",
                "market_cap_basic": 3e12,
                "change": 2.5,
                "Perf.W": 5.0,
                "Perf.1M": 10.0,
                "Perf.3M": 20.0,
                "Perf.6M": 30.0,
            }
        ]
    )
    cache.put(f"{SNAPSHOT_VERSION}:{earlier}", frame_dump(pool))
    cache.put(f"{BENCHMARK_VERSION}:{earlier}:AMEX:SPY", {"1d": 1.0, "1w": 2.0, "1m": 3.0, "3m": 4.0, "6m": 5.0})

    provider = TradingViewProvider(cache)
    window = SimpleNamespace(as_of=target, can_refresh=False)
    frame, meta = provider.fetch(window, lambda *a: None, require_performance=True)
    assert len(frame) == 1
    assert meta["snapshot_cached"] is True
    assert meta["snapshot_calls"] == 0
    assert meta["snapshot_as_of"] == earlier.isoformat()
    assert meta["snapshot_stale"] is True

    # Dec 17 15:25 UTC = 10:25 AM EST (intraday): window.as_of is Dec 16, can_refresh is False.
    intraday_now = datetime(2026, 12, 17, 15, 25, tzinfo=timezone.utc)
    resolved_as_of, overview, stocks, spy_returns = load_industry_rankings(cache_dir=tmp_path, now=intraday_now)
    assert resolved_as_of == earlier
    assert len(overview) == 1
    assert overview.iloc[0]["industry"] == "Semiconductors"
    assert overview.iloc[0]["1d"] == pytest.approx(2.5)
    assert len(stocks) == 1
    assert spy_returns["1d"] == pytest.approx(1.0)


def test_cache_cleanup_preserves_latest_snapshot_even_when_older_than_retention(tmp_path):
    cache = Cache(tmp_path)
    now = datetime(2026, 12, 20, 12, 0, tzinfo=timezone.utc).timestamp()
    day_seconds = 86_400.0
    older = date(2026, 12, 1)
    latest = date(2026, 12, 10)
    cache.put_many(
        {
            f"{SNAPSHOT_VERSION}:{older}": {"v": 1},
            f"{BENCHMARK_VERSION}:{older}:AMEX:SPY": {"1d": 0.5},
            f"{SNAPSHOT_VERSION}:{latest}": {"v": 2},
            f"{BENCHMARK_VERSION}:{latest}:AMEX:SPY": {"1d": 1.5},
        }
    )
    with cache.connect() as conn:
        conn.execute("UPDATE entries SET written = ?", (now - 10 * day_seconds,))

    outcome = cache.cleanup(retention_days=5, keep_as_of=date(2026, 12, 18), now=now)
    assert outcome["deleted"] == 2
    assert cache.get(f"{SNAPSHOT_VERSION}:{older}") is None
    assert cache.get(f"{BENCHMARK_VERSION}:{older}:AMEX:SPY") is None
    assert cache.get(f"{SNAPSHOT_VERSION}:{latest}") == {"v": 2}
    assert cache.get(f"{BENCHMARK_VERSION}:{latest}:AMEX:SPY") == {"1d": 1.5}


def test_snapshot_sync_worker_skips_intraday_and_syncs_after_close(tmp_path, as_of, make_pool):
    calls = []

    class FakeProvider:
        def __init__(self, cache):
            self.cache = cache

        def fetch(self, window, progress, *, require_performance=False):
            calls.append(("fetch", window.as_of, require_performance))
            self.cache.put(f"{SNAPSHOT_VERSION}:{window.as_of}", frame_dump(make_pool(1)))
            return make_pool(1), {"snapshot_cached": False, "snapshot_calls": 1}

        def fetch_benchmark(self, window):
            calls.append(("benchmark", window.as_of))
            self.cache.put(f"{BENCHMARK_VERSION}:{window.as_of}:AMEX:SPY", {"1d": 1.0})
            return {"1d": 1.0}

    intraday_worker = SnapshotSyncWorker(
        cache_dir=tmp_path,
        enabled=True,
        window_fn=lambda: SimpleNamespace(as_of=as_of, can_refresh=False, next_ready=None),
        provider_factory=FakeProvider,
    )
    assert intraday_worker.run_once() is False
    assert calls == []

    after_close_worker = SnapshotSyncWorker(
        cache_dir=tmp_path,
        enabled=True,
        window_fn=lambda: SimpleNamespace(as_of=as_of, can_refresh=True, next_ready=None),
        provider_factory=FakeProvider,
    )
    assert after_close_worker.run_once() is True
    assert calls == [("fetch", as_of, True), ("benchmark", as_of)]
    # Second run is a no-op once both snapshot and benchmark are cached.
    assert after_close_worker.run_once() is False
    assert len(calls) == 2
