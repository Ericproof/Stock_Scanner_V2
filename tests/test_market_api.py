"""API integration tests for the background whole-market scan workflow.

Verifies `POST /api/market-scan` (202/409/422), progress polling via
`GET /api/market-scan/status`, persisted result retrieval via
`GET /api/market-scan/result`, legacy performance key compatibility, and preservation
of prior results when a new scan fails.
"""

from functools import partial
from threading import Event
from time import monotonic, sleep

from fastapi.testclient import TestClient

from backend.api.main import create_app
from backend.api.routers import market
from backend.application.scan_jobs import MarketScanJobs
from backend.application.scanner import cached_volume_health, last_result
from backend.data.cache import Cache
from backend.data.providers import BARS_VERSION, frame_dump
from backend.domain.models import DataProblem, ScanResult, UptrendConfig


def wait_for_job(client, state):
    deadline = monotonic() + 3
    while monotonic() < deadline:
        job = client.get("/api/market-scan/status").json()
        if job and job["state"] == state:
            return job
        sleep(0.01)
    raise AssertionError(f"Scan did not reach {state}: {job}")


def test_scan_runs_in_background_and_exposes_the_saved_result(tmp_path, as_of, monkeypatch):
    cache = Cache(tmp_path)
    entered = Event()
    resume = Event()

    def run(config, *, progress):
        assert config.groups == ("confirmed", "early")
        progress(0.5, "读取日线")
        entered.set()
        assert resume.wait(3)
        result = ScanResult(
            as_of,
            config,
            stocks=[
                {
                    "ticker": "NYSE:TEST",
                    "group": "early",
                    "sector": "Technology services",
                    "industry": "Packaged Software",
                    "return_pct": 7,
                    "pending": ["EMA50 尚未上穿 EMA200"],
                },
            ],
            metadata={
                "market_lights": {"light": "yellow"},
                "history_covered": 10,
                "history_requested": 10,
            },
        )
        cache.save_result(result)
        return result

    monkeypatch.setattr(market, "last_result", partial(last_result, cache_dir=tmp_path))
    (tmp_path / "index.html").write_text('<div id="root"></div>')
    app = create_app(tmp_path)
    app.state.market_scan_jobs = MarketScanJobs(run)
    with TestClient(app) as client:
        assert client.get("/market-scan").text == '<div id="root"></div>'
        assert client.get("/api/market-scan/result").json() is None
        assert client.post("/api/market-scan", json={"min_market_cap_usd": -1}).status_code == 422
        filters = {"min_market_cap_usd": 5e9, "outperform_spy": False, "near_high_enabled": True}
        response = client.post("/api/market-scan", json=filters)
        assert response.status_code == 202
        try:
            assert entered.wait(3)
            assert client.get("/api/market-scan/status").json()["progress"] == 0.5
            assert client.post("/api/market-scan", json={}).status_code == 409
        finally:
            resume.set()
        assert wait_for_job(client, "complete")["id"] == response.json()["id"]
        result = client.get("/api/market-scan/result").json()
        assert result["filters"] == filters
        assert result["market_light"] == "yellow"
        assert result["stocks"][0]["performance"] == {
            "1d": {"return_pct": None, "rank": None},
            "1w": {"return_pct": None, "rank": None},
            "1m": {"return_pct": None, "rank": None},
            "3m": {"return_pct": None, "rank": None},
            "6m": {"return_pct": 7, "rank": None},
            "1y": {"return_pct": None, "rank": None},
        }


def test_source_error_keeps_the_previous_result_and_allows_retry(tmp_path, as_of, monkeypatch):
    cache = Cache(tmp_path)
    cache.save_result(ScanResult(as_of, UptrendConfig()))

    def fail(*args, **kwargs):
        raise DataProblem("行情快照尚未更新")

    monkeypatch.setattr(market, "last_result", partial(last_result, cache_dir=tmp_path))
    app = create_app()
    app.state.market_scan_jobs = MarketScanJobs(fail)
    with TestClient(app) as client:
        assert client.post("/api/market-scan", json={}).status_code == 202
        assert wait_for_job(client, "failed")["message"] == "行情快照尚未更新"
        assert client.get("/api/market-scan/result").json()["as_of"] == as_of.isoformat()
        assert client.post("/api/market-scan", json={}).status_code == 202
        wait_for_job(client, "failed")


def test_saved_result_hydrates_volume_health_from_cached_bars(tmp_path, as_of, make_bars, monkeypatch):
    cache = Cache(tmp_path)
    closes = [100.0] * 40
    volumes = [1_000_000.0] * 40
    price = 100.0
    for day in range(20):
        if day in (12, 15, 19):
            price -= 1.0
            vol = 3_000_000.0
        else:
            price += 0.5
            vol = 1_000_000.0
        closes.append(price)
        volumes.append(vol)
    bars = make_bars(closes)
    bars["Volume"] = volumes
    cache.put(f"{BARS_VERSION}:{as_of}:NYSE:DIST", frame_dump(bars))
    cache.save_result(
        ScanResult(
            as_of,
            UptrendConfig(),
            stocks=[
                {
                    "ticker": "NYSE:DIST",
                    "group": "confirmed",
                    "sector": "Tech",
                    "industry": "Software",
                    "return_pct": 12.0,
                    "pending": [],
                }
            ],
            metadata={"market_lights": {"light": "green"}, "history_covered": 1, "history_requested": 1},
        )
    )
    monkeypatch.setattr(market, "last_result", partial(last_result, cache_dir=tmp_path))
    monkeypatch.setattr(market, "cached_volume_health", partial(cached_volume_health, cache_dir=tmp_path))
    with TestClient(create_app()) as client:
        payload = client.get("/api/market-scan/result").json()
        stock = payload["stocks"][0]
        assert stock["volume_status"] == "warning"
        assert stock["heavy_down_days_10d"] == 3
        assert stock["heavy_down_days_20d"] == 3
        assert stock["up_down_volume_ratio"] > 0
        assert stock["volume_ratio"] > 1.5
