"""FastAPI router exposing industry and per-industry stock leaderboards as JSON.

Provides:
- `GET /api/industries`: Top 20 industries ranked by equal-weight return for a period.
- `GET /api/industries/{industry}`: Top 50 stocks (market cap >= $5B) within an industry.
"""

from fastapi import APIRouter, HTTPException
from pandas import isna
from requests.exceptions import RequestException

from ...application.industry_rankings import load_industry_rankings
from ...application.scanner import cached_volume_health
from ...domain.industry import compare_with_benchmark, rank_performance
from ...domain.models import INDUSTRY_MIN_CAP_USD, DataProblem
from ..schemas.industries import IndustryRanking, Period, StockRanking

router = APIRouter(prefix="/api/industries", tags=["industries"])


def load_snapshot():
    """Load the latest industry ranking snapshot, mapping data/network errors to HTTP 503."""
    try:
        return load_industry_rankings()
    except DataProblem as error:
        raise HTTPException(503, str(error)) from error
    except (RequestException, OSError) as error:
        raise HTTPException(503, "暂时无法读取行情快照，请稍后重试") from error


def top_rows(rows, period, name_column, limit):
    """Filter to rows ranked in `period`, sort by rank then name, and slice to `limit`."""
    # Keep the original ranks. Sort ties by name before taking the top rows.
    rank = f"rank_{period}"
    ranked = rows.loc[rows[rank].notna()]
    return ranked.sort_values([rank, name_column]).head(limit).to_dict("records"), len(ranked)


def performance(row, period, spy_return_pct=None):
    """Extract return, rank, and SPY comparison for one period, converting NaNs to JSON null."""
    # Convert pandas missing values to JSON null.
    change = row[period]
    rank = row[f"rank_{period}"]
    return_pct = None if isna(change) else change
    excess_spy_pct, vs_spy = compare_with_benchmark(return_pct, spy_return_pct)
    return {
        "return_pct": return_pct,
        "rank": None if isna(rank) else rank,
        "excess_spy_pct": excess_spy_pct,
        "vs_spy": vs_spy,
    }


@router.get("", response_model=IndustryRanking)
def list_industries(period: Period = Period.DAY):
    """Return the top 20 industries sorted by the requested return period."""
    as_of, overview, _, spy_returns = load_snapshot()
    rows, ranked_count = top_rows(overview, period, "industry", 20)
    return {
        "as_of": as_of,
        "period": period,
        "min_market_cap_usd": INDUSTRY_MIN_CAP_USD,
        "ranked_count": ranked_count,
        "spy_return_pct": spy_returns.get(period),
        "industries": [
            {
                "industry": row["industry"],
                "member_count": row["member_count"],
                "performance": {
                    key: {
                        **performance(row, key, spy_returns.get(key)),
                        "sample_count": row[f"samples_{key}"],
                    }
                    for key in Period
                },
            }
            for row in rows
        ],
    }


# Use a path parameter because some TradingView industry names contain slashes.
@router.get("/{industry:path}", response_model=StockRanking)
def list_industry_stocks(industry: str, period: Period = Period.DAY):
    """Return the top 50 qualifying stocks inside a single industry for the requested period."""
    as_of, _, stocks, spy_returns = load_snapshot()
    members = stocks.loc[stocks.industry.eq(industry)]
    if members.empty:
        raise HTTPException(404, "该行业不存在或暂无市值达标的股票")
    # Rank the full industry before selecting the top 50.
    rows, ranked_count = top_rows(rank_performance(members), period, "ticker", 50)
    volume_by_ticker = cached_volume_health(as_of, [row["ticker"] for row in rows])
    return {
        "as_of": as_of,
        "period": period,
        "min_market_cap_usd": INDUSTRY_MIN_CAP_USD,
        "ranked_count": ranked_count,
        "spy_return_pct": spy_returns.get(period),
        "industry": industry,
        "member_count": len(members),
        "stocks": [
            {
                "ticker": row["ticker"],
                "market_cap_usd": row["market_cap_usd"],
                **volume_by_ticker.get(row["ticker"], {}),
                "performance": {
                    key: {
                        **performance(row, key, spy_returns.get(key)),
                        "rs_score": None if isna(row[f"rs_{key}"]) else int(row[f"rs_{key}"]),
                    }
                    for key in Period
                },
            }
            for row in rows
        ],
    }
