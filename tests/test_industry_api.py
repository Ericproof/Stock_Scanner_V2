"""API integration tests for `/api/industries`, `/api/industries/{industry}`, and SPA routes.

Verifies Top-20 industry ranking, Top-50 stock ranking, inclusive $5B market-cap
filtering, slash-containing industry URLs, static asset/SPA fallback serving, and
HTTP 404/422/503 error responses.
"""

from urllib.parse import quote

import pandas as pd
import pytest
from fastapi.testclient import TestClient

from backend.api.main import create_app
from backend.api.routers import industries
from backend.domain.industry import compare_with_benchmark, industry_leaderboard
from backend.domain.models import DataProblem

DETAIL = "Internet Software/Services"
SPY_RETURNS = {"1d": 20.0, "1w": 15.0, "1m": None, "3m": None, "6m": None}


@pytest.fixture
def client(monkeypatch, tmp_path, as_of):
    day = as_of.isoformat()
    members = [
        {
            "industry": DETAIL,
            "ticker": f"NYSE:S{index:02}",
            "market_cap_basic": 5e9,
            "snapshot_date": day,
            "change": float(index),
            "Perf.W": -float(index),
        }
        for index in range(52)
    ]
    others = [
        {
            "industry": f"Industry {index:02}",
            "ticker": f"NYSE:I{index:02}",
            "market_cap_basic": 6e9,
            "snapshot_date": day,
            "change": float(index),
            "Perf.W": float(index),
        }
        for index in range(22)
    ]
    excluded = [
        {
            "industry": name,
            "ticker": f"NYSE:X{index}",
            "market_cap_basic": cap,
            "snapshot_date": day,
            "change": 9999.0,
            "Perf.W": 9999.0,
        }
        for index, (name, cap) in enumerate(((DETAIL, 4_999_999_999), (DETAIL, None), ("Small only", 4e9)))
    ]
    snapshot = pd.DataFrame([*members, *others, *excluded])
    monkeypatch.setattr(
        industries,
        "load_industry_rankings",
        lambda: (as_of, *industry_leaderboard(snapshot, as_of), SPY_RETURNS),
    )
    (tmp_path / "index.html").write_text('<div id="root"></div>')
    (tmp_path / "favicon.svg").write_text("<svg></svg>")
    (tmp_path / "assets").mkdir()
    (tmp_path / "assets" / "app.js").write_text("export {};")
    with TestClient(create_app(tmp_path)) as session:
        yield session


def test_industries_top_20_rank_by_selected_period_and_exclude_small_caps(client):
    daily = client.get("/api/industries").json()
    assert daily["period"] == "1d"
    assert daily["min_market_cap_usd"] == 5_000_000_000
    assert daily["ranked_count"] == 23
    assert daily["spy_return_pct"] == 20.0
    assert len(daily["industries"]) == 20
    leader = daily["industries"][0]
    assert leader["industry"] == DETAIL
    assert leader["member_count"] == 52
    assert leader["performance"]["1d"] == {
        "return_pct": 25.5,
        "rank": 1,
        "sample_count": 52,
        "excess_spy_pct": 5.5,
        "vs_spy": "outperform",
    }
    assert leader["performance"]["6m"] == {
        "return_pct": None,
        "rank": None,
        "sample_count": 0,
        "excess_spy_pct": None,
        "vs_spy": None,
    }
    by_name = {row["industry"]: row for row in daily["industries"]}
    assert by_name["Industry 20"]["performance"]["1d"]["vs_spy"] == "flat"
    assert by_name["Industry 20"]["performance"]["1d"]["excess_spy_pct"] == 0.0
    assert by_name["Industry 19"]["performance"]["1d"]["vs_spy"] == "underperform"
    assert by_name["Industry 19"]["performance"]["1d"]["excess_spy_pct"] == -1.0
    weekly = client.get("/api/industries?period=1w").json()
    assert weekly["spy_return_pct"] == 15.0
    assert weekly["industries"][0]["industry"] == "Industry 21"
    assert weekly["industries"][0]["performance"]["1w"]["vs_spy"] == "outperform"
    assert client.get("/api/industries?period=1y").status_code == 422


def test_compare_with_benchmark_classifies_outperform_underperform_flat_and_missing():
    assert compare_with_benchmark(2.5, 1.0) == (1.5, "outperform")
    assert compare_with_benchmark(0.5, 1.0) == (-0.5, "underperform")
    assert compare_with_benchmark(1.0, 1.0) == (0.0, "flat")
    assert compare_with_benchmark(1.002, 1.0) == (0.0, "flat")
    assert compare_with_benchmark(None, 1.0) == (None, None)
    assert compare_with_benchmark(1.0, None) == (None, None)


def test_industry_top_50_preserve_inclusive_cap_floor_and_detail_routes(client):
    path = f"/industries/{quote(DETAIL, safe='')}"
    weekly = client.get(f"/api{path}?period=1w").json()
    assert weekly["industry"] == DETAIL
    assert weekly["spy_return_pct"] == 15.0
    assert weekly["member_count"] == weekly["ranked_count"] == 52
    assert len(weekly["stocks"]) == 50
    assert weekly["stocks"][0]["ticker"] == "NYSE:S00"
    assert weekly["stocks"][0]["market_cap_usd"] == 5_000_000_000
    assert weekly["stocks"][0]["performance"]["1w"] == {
        "return_pct": 0.0,
        "rank": 1,
        "excess_spy_pct": -15.0,
        "vs_spy": "underperform",
        "rs_score": 70,
    }
    assert weekly["stocks"][0]["performance"]["6m"]["rs_score"] is None
    assert weekly["stocks"][-1]["performance"]["1w"]["rank"] == 50
    daily_stocks = client.get(f"/api{path}?period=1d").json()["stocks"]
    assert daily_stocks[0]["ticker"] == "NYSE:S51"
    assert daily_stocks[0]["performance"]["1d"]["rs_score"] == 99
    assert daily_stocks[0]["performance"]["1d"]["vs_spy"] == "outperform"
    assert client.get(f"{path}?period=1w").text == '<div id="root"></div>'
    assert client.get("/favicon.svg").status_code == 200
    assert client.get("/favicon.svg").headers["content-type"].startswith("image/svg+xml")
    assert client.get("/assets/app.js").status_code == 200
    assert client.get("/api/industries/Small%20only").status_code == 404
    assert client.get("/sectors", follow_redirects=False).headers["location"] == "/industries"


def test_industries_reports_unavailable_snapshot(client, monkeypatch):
    def no_snapshot():
        raise DataProblem("行情快照尚未更新")

    monkeypatch.setattr(industries, "load_industry_rankings", no_snapshot)
    response = client.get("/api/industries")
    assert response.status_code == 503
    assert response.json()["detail"] == "行情快照尚未更新"
