"""FastAPI application factory that serves both JSON APIs and the built React SPA.

Mounts the industry ranking and whole-market scan routers, attaches the in-process
background job manager to `app.state`, serves Vite's static assets under `/assets`,
and returns `index.html` for client-side routes so deep links and page refreshes work.
"""

from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles

from ..application.cache_maintenance import CacheCleanupWorker
from ..application.scan_jobs import MarketScanJobs
from ..application.snapshot_sync import SnapshotSyncWorker
from ..data.cache import DEFAULT_CACHE
from .routers.industries import router as industries_router
from .routers.market import router as market_router

# Default build output directory produced by `npm --prefix frontend run build`.
FRONTEND_DIST = Path(__file__).resolve().parents[2] / "frontend" / "dist"


def create_app(
    frontend_dist: Path = FRONTEND_DIST,
    *,
    cache_dir: Path | None = None,
    cleanup_interval_days: float | None = None,
    cache_retention_days: float | None = None,
    cleanup_check_interval_seconds: float = 3600,
    enable_snapshot_sync: bool | None = None,
) -> FastAPI:
    """Create and configure the FastAPI application instance."""
    resolved_cache_dir = DEFAULT_CACHE if cache_dir is None else cache_dir
    cleanup_worker = CacheCleanupWorker(
        cache_dir=resolved_cache_dir,
        interval_days=cleanup_interval_days,
        retention_days=cache_retention_days,
        check_interval_seconds=cleanup_check_interval_seconds,
    )
    snapshot_sync_worker = SnapshotSyncWorker(
        cache_dir=resolved_cache_dir,
        enabled=enable_snapshot_sync,
    )

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        cleanup_worker.start()
        snapshot_sync_worker.start()
        try:
            yield
        finally:
            snapshot_sync_worker.stop()
            cleanup_worker.stop()

    app = FastAPI(title="Trend Scanner API", lifespan=lifespan)
    app.include_router(industries_router)
    app.include_router(market_router)
    # Single-process background job coordinator for whole-market trend scans.
    app.state.market_scan_jobs = MarketScanJobs()
    app.state.cache_cleanup_worker = cleanup_worker
    app.state.snapshot_sync_worker = snapshot_sync_worker
    app.mount("/assets", StaticFiles(directory=frontend_dist / "assets", check_dir=False), name="assets")

    @app.get("/api/health", include_in_schema=False)
    def health():
        """Lightweight readiness probe for container healthchecks."""
        return {"status": "ok"}

    @app.get("/favicon.svg", include_in_schema=False)
    def favicon():
        icon = frontend_dist / "favicon.svg"
        if not icon.is_file():
            raise HTTPException(404, "Favicon not found")
        return FileResponse(icon, media_type="image/svg+xml")

    @app.get("/", include_in_schema=False)
    @app.get("/sectors", include_in_schema=False)
    def redirect_to_industries():
        """Redirect the root and legacy `/sectors` URLs to the industry leaderboard."""
        return RedirectResponse("/industries")

    # Serve the React entry point for every SPA route so bookmarks work on refresh.
    @app.get("/market-scan", include_in_schema=False)
    @app.get("/industries", include_in_schema=False)
    @app.get("/industries/{industry:path}", include_in_schema=False)
    def frontend():
        index = frontend_dist / "index.html"
        if not index.is_file():
            raise HTTPException(503, "前端尚未构建，请在 frontend 目录运行 npm ci 和 npm run build")
        return FileResponse(index)

    return app


# Default ASGI application instance imported by `app.py` and FastAPI CLI.
app = create_app()
