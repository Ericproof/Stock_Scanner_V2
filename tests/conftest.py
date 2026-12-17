"""Shared pytest fixtures for synthetic market snapshots, OHLCV bars, and reference dates."""

from datetime import date

import numpy as np
import pandas as pd
import pytest

from backend.domain.calendar import sessions


@pytest.fixture(autouse=True)
def disable_default_cache_cleanup(monkeypatch):
    """Prevent tests using default `create_app()` from mutating the local repository cache or hitting live APIs."""
    monkeypatch.setenv("STOCK_SCANNER_CACHE_CLEANUP_DAYS", "0")
    monkeypatch.setenv("STOCK_SCANNER_AUTO_SYNC_SNAPSHOT", "0")


@pytest.fixture
def as_of():
    """Fixed NYSE trading session date shared across unit and API tests."""
    return date(2026, 10, 30)


@pytest.fixture
def make_pool(as_of):
    """Factory fixture producing synthetic TradingView-style stock universe DataFrames."""
    def make(count=100):
        return pd.DataFrame(
            [
                {
                    "ticker": f"NASDAQ:T{i:04d}",
                    "close": 100.0,
                    "snapshot_date": as_of.isoformat(),
                    "listing_date": "2020-01-01",
                    "sector": "Technology services",
                    "industry": "Software",
                }
                for i in range(count)
            ]
        )

    return make


@pytest.fixture
def make_bars(as_of):
    """Factory fixture producing valid daily OHLCV DataFrames aligned to NYSE sessions."""
    def make(closes=None, count=100):
        values = np.asarray(closes if closes is not None else np.linspace(80, 100, count), dtype=float)
        return pd.DataFrame(
            {"High": values + 2, "Low": values - 2, "Close": values, "Volume": 1_000_000.0},
            index=pd.to_datetime(sessions(as_of, len(values))),
        )

    return make
