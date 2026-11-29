"""FastAPI router for starting, polling, and retrieving whole-market trend scans.

Provides:
- `GET /api/market-scan/status`: Poll current background job status and progress.
- `POST /api/market-scan`: Kick off a single background scan (HTTP 202, or 409 if busy).
- `GET /api/market-scan/result`: Read the latest persisted scan result from SQLite.
"""

from dataclasses import asdict

from fastapi import APIRouter, HTTPException, Request

from ...application.scan_jobs import JobStatus, ScanInProgress
from ...application.scanner import cached_volume_health, last_result
from ...domain.models import MARKET_RETURN_PERIODS, UptrendConfig
from ..schemas.market import MarketScanResult, ScanFilters

router = APIRouter(prefix="/api/market-scan", tags=["market-scan"])


@router.get("/status", response_model=JobStatus | None)
def scan_status(request: Request):
    """Return the latest background scan job state, or null if no job has run yet."""
    return request.app.state.market_scan_jobs.status()


@router.post("", status_code=202, response_model=JobStatus)
def start_scan(filters: ScanFilters, request: Request):
    """Start an asynchronous whole-market scan with the submitted filter parameters."""
    try:
        return request.app.state.market_scan_jobs.start(UptrendConfig(**filters.model_dump()))
    except ScanInProgress as error:
        raise HTTPException(409, "已有扫描正在运行。") from error


@router.get("/result", response_model=MarketScanResult | None)
def saved_result():
    """Return the most recently persisted market scan result formatted for the React UI."""
    try:
        result = last_result()
    except (ValueError, OSError) as error:
        raise HTTPException(503, "无法读取已保存的扫描结果。") from error
    if result is None:
        return None

    missing_volume = [stock["ticker"] for stock in result.stocks if "volume_status" not in stock]
    hydrated_volume = cached_volume_health(result.as_of, missing_volume) if missing_volume else {}
    rows = []
    for stock in result.stocks:
        # Accept legacy monthly keys from snapshots saved before the six-period ranking.
        returns = stock.get("returns_pct", {"6": stock.get("return_pct")})
        ranks = stock.get("ranks", {})
        performance = {
            period: {
                "return_pct": returns.get(period, returns.get(period.removesuffix("m"))),
                "rank": ranks.get(period, ranks.get(period.removesuffix("m"))),
            }
            for period in MARKET_RETURN_PERIODS
        }
        extra_volume = hydrated_volume.get(stock["ticker"], {}) if "volume_status" not in stock else {}
        rows.append({**extra_volume, **stock, "performance": performance})
    return {
        "as_of": result.as_of,
        "complete": result.complete,
        "filters": asdict(result.config),
        "market_light": result.metadata.get("market_lights", {}).get("light"),
        "history_covered": result.metadata.get("history_covered", 0),
        "history_requested": result.metadata.get("history_requested", 0),
        "stocks": rows,
    }
