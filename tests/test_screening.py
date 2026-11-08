from dataclasses import replace

import numpy as np
import pytest

from stock_scanner.domain.models import ConsolidationConfig, MomentumConfig
from stock_scanner.domain.screening import evaluate_candidates, rank_and_select


def run(pool, metrics, config, as_of):
    candidates, meta, issues, stages = rank_and_select(pool, config, as_of)
    return evaluate_candidates(candidates, metrics, {}, config, as_of, meta, issues, stages)


@pytest.mark.parametrize("percent,k", [(1, 11), (2, 21), (5, 51), (10, 101)])
def test_percent_round_up_before_market_cap(make_pool, as_of, percent, k):
    pool = make_pool(1001)
    pool.loc[0, "market_cap"] = 1
    candidates, meta, _, _ = rank_and_select(pool, MomentumConfig(top_percent=percent), as_of)
    assert meta["rank_base"] == 1001
    assert meta["rank_cutoff"] == k
    assert candidates["rank"].tolist() == list(range(2, k + 1))


@pytest.mark.parametrize("bad", [0, 11, 2.5, True, float("nan")])
def test_invalid_percent(bad):
    with pytest.raises(ValueError):
        MomentumConfig(top_percent=bad)


@pytest.mark.parametrize("sector", [None, "energy"])
@pytest.mark.parametrize("setup", ["midterm", "shortterm"])
def test_disabled_rank_filter_keeps_full_scope_and_other_filters(
    make_pool, make_metrics, as_of, sector, setup
):
    pool = make_pool(100)
    pool["sector_key"] = "technology"
    pool.loc[90:, "sector_key"] = "energy"
    pool.loc[99, "market_cap"] = 1
    metrics = make_metrics(pool.ticker)
    for values in metrics.values():
        values["trend_setup"]["setup"] = setup
    metrics["NASDAQ:T0098"]["adr20"] = 1
    cfg = MomentumConfig(sector=sector, setup=setup, top_percent_enabled=False)
    result = run(pool.iloc[::-1], metrics, cfg, as_of)
    base = 10 if sector else 100
    assert result.metadata["rank_base"] == result.metadata["rank_cutoff"] == base
    assert result.metadata["top_percent"] is None
    assert result.metadata["top_percent_enabled"] is False
    assert [stock["rank"] for stock in result.stocks] == list(range(1, base - 1))
    if sector:
        assert all(stock["sector_key"] == sector for stock in result.stocks)
    assert result.stocks[-1]["ticker"] == "NASDAQ:T0097"
    assert any("涨幅排名筛选关闭" in stage["step"] for stage in result.stages)
    assert not any("涨幅前10%" in stage["step"] for stage in result.stages)
    enabled = run(pool, metrics, replace(cfg, top_percent_enabled=True), as_of)
    assert enabled.metadata["rank_cutoff"] == (1 if sector else 10)


@pytest.mark.parametrize("bad", [None, 0, 1, "false"])
def test_invalid_rank_filter_switch(bad):
    with pytest.raises(ValueError, match="涨幅排名筛选开关"):
        MomentumConfig(top_percent_enabled=bad)


def test_equal_returns_ticker_tiebreak_no_expansion(make_pool, as_of):
    pool = make_pool(100).iloc[::-1]
    pool["return_3M"] = -5
    chosen, _, _, _ = rank_and_select(pool, MomentumConfig(), as_of)
    assert chosen.ticker.tolist() == [f"NASDAQ:T{i:04d}" for i in range(10)]


@pytest.mark.parametrize(
    "field,value,passed",
    [
        ("ema20", 100, True),
        ("ema20", 99.99, True),
        ("ema20", 100.01, True),
        ("adr20", 3.5, True),
        ("adr20", 3.499, False),
        ("adr20", 3.501, True),
        ("dollar_volume20", 50_000_000, False),
        ("dollar_volume20", 50_000_001, True),
        ("ema50", None, False),
        ("ema10", 80, True),
        ("ema50_change5", -10, True),
    ],
)
def test_four_conditions_and_auxiliary_fields(make_pool, make_metrics, as_of, field, value, passed):
    pool = make_pool(1)
    metrics = make_metrics(pool.ticker)
    metrics[pool.ticker[0]][field] = value
    result = run(pool, metrics, MomentumConfig(), as_of)
    assert bool(result.stocks) is passed


def test_cap_equal_disable_and_no_ema200(make_pool, make_metrics, as_of):
    pool = make_pool(1)
    metrics = make_metrics(pool.ticker)
    assert len(run(pool, metrics, MomentumConfig(), as_of).stocks) == 1
    pool.loc[0, "market_cap"] = 1
    assert not run(pool, metrics, MomentumConfig(), as_of).stocks
    assert len(run(pool, metrics, MomentumConfig(min_market_cap=0), as_of).stocks) == 1


def test_no_refill_and_final_limit(make_pool, make_metrics, as_of):
    pool = make_pool(100)
    metrics = make_metrics(pool.ticker)
    metrics[pool.ticker[0]]["adr20"] = 1
    cfg = MomentumConfig(top_percent=1)
    assert not run(pool, metrics, cfg, as_of).stocks
    cfg = replace(cfg, top_percent=10, max_results=2)
    result = run(pool, metrics, cfg, as_of)
    assert [s["rank"] for s in result.stocks] == [2, 3]
    assert result.metadata["matched_count"] == 9


def test_subset_and_period_switch(make_pool, make_metrics, as_of):
    pool = make_pool()
    metrics = make_metrics(pool.ticker)
    pool["return_1M"] = pool["return_3M"].iloc[::-1].to_numpy()
    small = run(pool, metrics, MomentumConfig(top_percent=2), as_of)
    large = run(pool, metrics, MomentumConfig(top_percent=10), as_of)
    assert {v["ticker"] for v in small.stocks} <= {v["ticker"] for v in large.stocks}
    other = run(pool, metrics, MomentumConfig(top_percent=1, period="1M"), as_of)
    assert other.stocks[0]["ticker"] == "NASDAQ:T0099"


@pytest.mark.parametrize(
    "field,value", [("adr20", np.nan), ("ema20", None), ("daily_date", "2026-10-29"), ("daily_close", 103)]
)
def test_bad_necessary_data_marks_partial(make_pool, make_metrics, as_of, field, value):
    pool = make_pool(1)
    metrics = make_metrics(pool.ticker)
    metrics[pool.ticker[0]][field] = value
    result = run(pool, metrics, MomentumConfig(), as_of)
    assert not result.stocks
    assert not result.complete


def test_ranking_missing_period_and_new_listing(make_pool, as_of):
    pool = make_pool(3)
    pool.loc[0, "return_3M"] = np.nan
    pool.loc[1, "listing_date"] = "2026-10-01"
    chosen, meta, issues, _ = rank_and_select(pool, MomentumConfig(), as_of)
    assert meta["rank_base"] == 1
    assert chosen.ticker.tolist() == ["NASDAQ:T0002"]
    assert {v["fatal"] for v in issues} == {True, False}


def test_empty_pool_and_base_has_no_percent(make_pool, as_of):
    chosen, meta, _, _ = rank_and_select(make_pool(0), MomentumConfig(), as_of)
    assert chosen.empty and meta["rank_cutoff"] == 0
    chosen, meta, _, _ = rank_and_select(make_pool(100), ConsolidationConfig(), as_of)
    assert len(chosen) == meta["rank_cutoff"] == 100


def test_sector_ranks_own_universe_before_filters_without_refill(make_pool, make_metrics, as_of):
    pool = make_pool(111)
    pool["sector_key"] = "technology"
    pool.loc[90:, "sector_key"] = "energy"
    # 能源21只全在全市场排名靠后；应取板块内前3只，而不是全市场前10%与板块的交集。
    pool.loc[90, "market_cap"] = 1
    metrics = make_metrics(pool.ticker)
    metrics[pool.ticker[91]]["adr20"] = 1
    cfg = MomentumConfig(sector="energy")
    result = run(pool, metrics, cfg, as_of)
    assert result.metadata["rank_base"] == 21
    assert result.metadata["rank_cutoff"] == 3
    assert result.metadata["ranking_scope"] == "sector"
    assert [(s["ticker"], s["rank"], s["sector_key"]) for s in result.stocks] == [
        ("NASDAQ:T0092", 3, "energy")
    ]
    market = run(pool, metrics, MomentumConfig(), as_of)
    assert market.metadata["rank_base"] == 111
    assert all(s["sector_key"] == "technology" for s in market.stocks)


def test_sector_ranking_period_ties_bad_data_and_empty(make_pool, as_of):
    pool = make_pool(30)
    pool["sector_key"] = "technology"
    pool.loc[20:, "sector_key"] = "energy"
    pool["return_1M"] = -5
    pool.loc[20, "return_1M"] = np.nan
    pool.loc[21, "snapshot_date"] = "2026-10-29"
    pool.loc[22, "listing_date"] = "2026-10-01"
    # 其他板块行情异常不影响所选板块完整性。
    pool.loc[0, "snapshot_date"] = "bad"
    cfg = MomentumConfig(sector="energy", period="1M")
    chosen, meta, issues, _ = rank_and_select(pool.iloc[::-1], cfg, as_of)
    assert meta["rank_base"] == 7 and meta["rank_cutoff"] == 1
    assert chosen.ticker.tolist() == ["NASDAQ:T0023"]
    assert len(issues) == 3 and sum(i["fatal"] for i in issues) == 2
    empty, meta, _, _ = rank_and_select(pool, replace(cfg, sector="utilities"), as_of)
    assert empty.empty and meta["rank_base"] == 0


def test_sector_requires_membership_and_valid_config(make_pool, as_of):
    with pytest.raises(ValueError, match="缺少11板块分类"):
        rank_and_select(make_pool(10), MomentumConfig(sector="energy"), as_of)
    for kwargs in ({"sector": "bogus"}, {"sector": "energy", "top_percent": 5}):
        with pytest.raises(ValueError):
            MomentumConfig(**kwargs)


@pytest.mark.parametrize("sector", [None, "energy"])
@pytest.mark.parametrize("threshold,passed", [(2.0, True), (3.5, True), (3.6, False)])
def test_adjustable_adr_applies_actual_threshold(make_pool, make_metrics, as_of, sector, threshold, passed):
    pool = make_pool(1)
    pool["sector_key"] = "energy"
    metrics = make_metrics(pool.ticker)
    result = run(pool, metrics, MomentumConfig(sector=sector, adr_min=threshold), as_of)
    assert bool(result.stocks) is passed
    if not passed:
        assert any("ADR20低于3.6%" in issue["reason"] for issue in result.issues)


@pytest.mark.parametrize("threshold", [-0.1, 100.1, True, float("nan"), float("inf")])
def test_invalid_adr_threshold(threshold):
    with pytest.raises(ValueError, match="ADR20最低值"):
        MomentumConfig(adr_min=threshold)
