"""Uvicorn ASGI entry point for the Stock Scanner web application.

Re-exports the configured FastAPI `app` instance from `backend.api.main` so
local development (`uvicorn app:app`) and Docker containers share one root
startup module.
"""

from backend.api.main import app

__all__ = ["app"]
