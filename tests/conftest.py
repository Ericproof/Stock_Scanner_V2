from datetime import date

import numpy as np
import pandas as pd
import pytest

from stock_scanner.domain.calendar import sessions


@pytest.fixture
def as_of():
    return date(2026, 10, 30)


@pytest.fixture
def make_pool(as_of):
    def make(count=100):
        return pd.DataFrame(
            [
                {
                    "ticker": f"NASDAQ:T{i:04d}",
                    "market_cap": 10_000_000_000,
                    "close": 100.0,
                    "return_1M": count - i,
                    "return_3M": count - i,
                    "return_6M": count - i,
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
    def make(closes=None, count=100):
        values = np.asarray(closes if closes is not None else np.linspace(80, 100, count), dtype=float)
        return pd.DataFrame(
            {"High": values + 2, "Low": values - 2, "Close": values, "Volume": 1_000_000.0},
            index=pd.to_datetime(sessions(as_of, len(values))),
        )

    return make


@pytest.fixture
def make_metrics(as_of):
    def make(tickers):
        return {
            ticker: {
                "daily_close": 100.0,
                "ema20": 99.0,
                "adr20": 3.5,
                "dollar_volume20": 50_000_001.0,
                "daily_date": as_of.isoformat(),
                "ema10": None,
                "ema50": 95.0,
                "ema150": 80.0,
                "trend_setup": {
                    "setup": "midterm",
                    "matched": True,
                    "reason": "",
                    "label": "中期多头·向上发散",
                },
                "structure": "辅助均线未提供",
            }
            for ticker in tickers
        }

    return make
