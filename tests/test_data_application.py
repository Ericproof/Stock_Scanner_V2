from datetime import datetime, timezone
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

from stock_scanner.application.scanner import last_result, scan
from stock_scanner.data.cache import Cache
from stock_scanner.data.providers import (
    BARS_VERSION,
    SNAPSHOT_VERSION,
    TradingViewProvider,
    YahooHistoryProvider,
    YahooSectorProvider,
    allowed_security,
    collect_pages,
    frame_dump,
)
from stock_scanner.domain.calendar import schedule
from stock_scanner.domain.models import ConsolidationConfig, DataProblem, MomentumConfig, ScanResult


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


def test_separate_results_partial_does_not_replace_complete(tmp_path, as_of):
    cache = Cache(tmp_path)
    complete = ScanResult(as_of, MomentumConfig(top_percent=2), stocks=[{"ticker": "NASDAQ:A"}])
    cache.save_result(complete)
    partial = ScanResult(as_of, MomentumConfig(top_percent=10), issues=[{"fatal": True}])
    cache.save_result(partial)
    cache.save_result(ScanResult(as_of, ConsolidationConfig()))
    assert not last_result("momentum", cache_dir=tmp_path).complete
    assert last_result("momentum", cache_dir=tmp_path, complete_only=True).config.top_percent == 2
    assert last_result("consolidation", cache_dir=tmp_path).config.mode == "consolidation"


def test_json_rejects_nonfinite_and_rule_versions(tmp_path, as_of):
    with pytest.raises(ValueError):
        Cache(tmp_path).put("nan", {"value": np.nan})
    payload = ScanResult(as_of, MomentumConfig()).payload()
    payload["version"] = "old"
    with pytest.raises(ValueError, match="其他规则"):
        ScanResult.from_payload(payload)


def test_adr_config_roundtrip_and_previous_default(as_of):
    result = ScanResult(as_of, MomentumConfig(sector="energy", adr_min=2.0))
    assert ScanResult.from_payload(result.payload()).config.adr_min == 2.0
    payload = result.payload()
    del payload["config"]["adr_min"]
    assert ScanResult.from_payload(payload).config.adr_min == 3.5


@pytest.mark.parametrize("sector", [None, "energy"])
def test_rank_filter_switch_saved_and_previous_default(tmp_path, as_of, sector):
    result = ScanResult(as_of, MomentumConfig(sector=sector, top_percent_enabled=False))
    Cache(tmp_path).save_result(result)
    assert last_result("momentum", cache_dir=tmp_path, sector=sector).config.top_percent_enabled is False
    payload = result.payload()
    del payload["config"]["top_percent_enabled"]
    assert ScanResult.from_payload(payload).config.top_percent_enabled is True


def test_setup_results_are_separate_and_old_momentum_version_rejected(tmp_path, as_of):
    cache = Cache(tmp_path)
    cache.save_result(ScanResult(as_of, MomentumConfig(top_percent=2)))
    cache.save_result(ScanResult(as_of, MomentumConfig(setup="shortterm", top_percent=5)))
    assert last_result("momentum", setup="midterm", cache_dir=tmp_path).config.top_percent == 2
    assert last_result("momentum", setup="shortterm", cache_dir=tmp_path).config.top_percent == 5
    payload = ScanResult(as_of, MomentumConfig()).payload()
    payload["version"] = "rewrite-2026-11-01-v1"
    with pytest.raises(ValueError, match="其他规则"):
        ScanResult.from_payload(payload)


def test_old_ratio_config_rejected_by_version_before_parsing(as_of):
    payload = ScanResult(as_of, MomentumConfig()).payload()
    payload["version"] = "ema-setups-2026-11-01-v1"
    payload["config"]["above50_min_pct"] = 80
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
    monkeypatch.setattr("stock_scanner.data.providers.time.sleep", lambda seconds: None)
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
    monkeypatch.setattr("stock_scanner.data.providers.time.sleep", lambda seconds: None)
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
    assert not days  # 少一根30分钟K线，不得用部分成交量伪造完整日线。


def test_service_pipeline_and_missing_industry(tmp_path, as_of, make_bars, make_pool):
    pool = make_pool(100)
    pool.loc[0, ["sector", "industry"]] = np.nan

    class TV:
        def fetch(self, window, progress, force):
            return pool, {"snapshot_cached": True}

    class Yahoo:
        def fetch(self, candidates, day, progress, force):
            assert len(candidates) == 1
            return {"NASDAQ:T0000": make_bars(np.geomspace(40, 100, 320))}, [], {"cached": 1}

    result = scan(
        MomentumConfig(top_percent=1),
        cache_dir=tmp_path,
        now=datetime(2026, 10, 30, 21, tzinfo=timezone.utc),
        snapshot_provider=TV(),
        history_provider=Yahoo(),
    )
    assert result.complete and result.stocks[0]["ticker"] == "NASDAQ:T0000"
    assert result.stocks[0]["sector"] == ""
    restored = last_result("momentum", cache_dir=tmp_path)
    assert restored.config.top_percent == 1 and restored.as_of == as_of


def test_service_reports_required_midterm_history_for_recent_listing(tmp_path, make_pool, make_bars):
    pool = make_pool(1)
    bars = make_bars(count=25)
    pool.loc[0, "listing_date"] = bars.index[0].date().isoformat()

    class TV:
        def fetch(self, *args):
            return pool, {}

    class Yahoo:
        def fetch(self, *args):
            return {"NASDAQ:T0000": bars}, [], {}

    result = scan(
        MomentumConfig(period="1M"),
        cache_dir=tmp_path,
        now=datetime(2026, 10, 30, 21, tzinfo=timezone.utc),
        snapshot_provider=TV(),
        history_provider=Yahoo(),
    )
    assert result.complete and not result.stocks
    assert any("169" in issue["reason"] for issue in result.issues)


def test_market_sector_setup_and_complete_results_are_isolated(tmp_path, as_of):
    cache = Cache(tmp_path)
    configs = [
        MomentumConfig(top_percent=2),
        MomentumConfig(sector="energy", period="1M"),
        MomentumConfig(sector="energy", setup="shortterm", period="6M"),
        MomentumConfig(sector="technology"),
    ]
    for cfg in configs:
        cache.save_result(ScanResult(as_of, cfg))
    partial_cfg = MomentumConfig(sector="energy", min_market_cap=0)
    cache.save_result(ScanResult(as_of, partial_cfg, issues=[{"fatal": True}]))
    for cfg in configs:
        restored = last_result(
            "momentum", sector=cfg.sector, setup=cfg.setup, cache_dir=tmp_path, complete_only=True
        )
        assert restored.config == cfg
    assert not last_result("momentum", sector="energy", cache_dir=tmp_path).complete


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
    assert "sector_key" not in pool  # 不修改共享全市场快照。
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


def test_sector_service_uses_selected_sector_and_shared_rules(tmp_path, as_of, make_pool, make_bars):
    pool = make_pool(100)

    class TV:
        def fetch(self, *args):
            return pool, {}

    class Sectors:
        def fetch(self, snapshot, sector, day, progress, force):
            assert sector == "energy" and day == as_of
            data = snapshot.copy()
            data["sector_key"] = "technology"
            data.loc[80:, "sector_key"] = sector
            return data, {"sector_source": "test"}

    class Yahoo:
        def fetch(self, candidates, day, *args):
            assert candidates.ticker.tolist() == ["NASDAQ:T0080", "NASDAQ:T0081"]
            return {t: make_bars(np.geomspace(40, 100, 320)) for t in candidates.ticker}, [], {}

    result = scan(
        MomentumConfig(sector="energy"),
        cache_dir=tmp_path,
        now=datetime(2026, 10, 30, 21, tzinfo=timezone.utc),
        snapshot_provider=TV(),
        history_provider=Yahoo(),
        sector_provider=Sectors(),
    )
    assert result.complete and len(result.stocks) == 2
    assert result.metadata["rank_base"] == 20
    assert all(s["sector_key"] == "energy" for s in result.stocks)
    assert last_result("momentum", cache_dir=tmp_path) is None
    assert last_result("momentum", sector="energy", cache_dir=tmp_path).config == result.config
