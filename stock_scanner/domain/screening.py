"""先在全市场或所选板块内排名，按开关截取候选；过滤后绝不重排或递补。"""

from datetime import date
from math import ceil

import numpy as np
import pandas as pd

from .consolidation import analyze_consolidation
from .models import LIQUIDITY_MIN, PERIOD_MONTHS, DataProblem, MomentumConfig, ScanResult
from .sectors import sector_label


def rank_and_select(snapshot: pd.DataFrame, config, as_of: date):
    data = snapshot.copy()
    issues, stages = [], [{"step": "基础股票池", "remaining": len(data)}]
    if data.empty:
        return data, {"rank_base": 0, "rank_cutoff": 0}, issues, stages
    if data.ticker.duplicated().any():
        raise ValueError("基础股票池包含重复完整代码，不能生成可靠排名")
    sector = config.sector if isinstance(config, MomentumConfig) else None
    rank_label = "全市场"
    if sector is not None:
        if "sector_key" not in data:
            raise DataProblem("缺少11板块分类，不能生成板块内排名")
        data = data.loc[data.sector_key.eq(sector)].copy()
        rank_label = f"板块内（{sector_label(sector)}）"
        stages.append({"step": "所选一级板块股票池", "remaining": len(data)})
    return_field = f"return_{config.period}"
    for name in (return_field, "close", "market_cap"):
        data[name] = pd.to_numeric(data[name], errors="coerce").replace([np.inf, -np.inf], np.nan)
    cutoff = (pd.Timestamp(as_of) - pd.DateOffset(months=PERIOD_MONTHS[config.period])).date()
    listing = pd.to_datetime(data.listing_date, errors="coerce").dt.date
    enough_history = listing.map(lambda d: pd.isna(d) or d <= cutoff)
    dated = data.snapshot_date.eq(as_of.isoformat())
    for _, row in data.iterrows():
        if not dated.loc[row.name]:
            issues.append({"ticker": row.ticker, "reason": "全市场快照日期与目标日期不一致", "fatal": True})
        elif not enough_history.loc[row.name]:
            issues.append({"ticker": row.ticker, "reason": "上市历史不足所选涨幅周期", "fatal": False})
        elif pd.isna(row[return_field]) or not row["close"] > 0:
            issues.append({"ticker": row.ticker, "reason": "所选涨幅或快照收盘价无效", "fatal": True})
    good = dated & enough_history & data[return_field].notna() & data.close.gt(0)
    ranked = data.loc[good].sort_values([return_field, "ticker"], ascending=[False, True]).copy()
    ranked["return_pct"] = ranked[return_field]
    ranked["rank"] = np.arange(1, len(ranked) + 1)
    n = len(ranked)
    rank_filter_enabled = isinstance(config, MomentumConfig) and config.top_percent_enabled
    k = ceil(n * config.top_percent / 100) if rank_filter_enabled else n
    stages.append({"step": f"所选周期有效{rank_label}排名", "remaining": n})
    selected = ranked.head(k)
    if rank_filter_enabled:
        stages.append({"step": f"{rank_label}涨幅前{config.top_percent}%", "remaining": len(selected)})
    elif isinstance(config, MomentumConfig):
        stages.append({"step": "涨幅排名筛选关闭（保留全部有效股票）", "remaining": len(selected)})
    metadata = {
        "rank_base": n,
        "rank_cutoff": k,
        "top_percent": config.top_percent if rank_filter_enabled else None,
        "top_percent_enabled": rank_filter_enabled,
        "ranking_scope": "sector" if sector else "market",
        "sector_key": sector,
    }
    if config.min_market_cap:
        for ticker in selected.loc[selected.market_cap.isna(), "ticker"]:
            issues.append({"ticker": ticker, "reason": "市值缺失，无法核验", "fatal": True})
        selected = selected.loc[selected.market_cap >= config.min_market_cap]
    stages.append({"step": "市值条件后待核验日线", "remaining": len(selected)})
    return selected, metadata, issues, stages


def evaluate_candidates(
    candidates, metrics: dict, histories: dict, config, as_of, metadata=None, issues=None, stages=None
):
    result = ScanResult(
        as_of, config, issues=list(issues or []), metadata=dict(metadata or {}), stages=list(stages or [])
    )
    adr_required = isinstance(config, MomentumConfig) or config.adr_enabled
    adr_stage = "ADR达标" if adr_required else "ADR仅作参考"
    counts = {"同日价格与指标有效": 0, "成交额达标": 0, adr_stage: 0, "价格或整理规则通过": 0}
    known_issues = {i["ticker"] for i in result.issues}
    for row in candidates.to_dict("records"):
        ticker = row["ticker"]
        values = metrics.get(ticker)
        if values is None:
            if ticker not in known_issues:
                result.issues.append({"ticker": ticker, "reason": "必要日线指标未提供", "fatal": True})
            continue
        setup = values.get("trend_setup") if isinstance(config, MomentumConfig) else None
        if setup is not None and setup.get("available") is False:
            result.issues.append({"ticker": ticker, "reason": setup["reason"], "fatal": False})
            continue
        price_fields = ["daily_close", "ema20"]
        if isinstance(config, MomentumConfig):
            price_fields += ["ema50", "ema150"]
        necessary = [values.get(k) for k in (*price_fields, "adr20", "dollar_volume20")]
        if (
            any(v is None or not np.isfinite(v) for v in necessary)
            or any(value <= 0 for value in necessary[: len(price_fields)])
            or min(necessary[-2:]) < 0
            or values.get("daily_date") != as_of.isoformat()
        ):
            result.issues.append({"ticker": ticker, "reason": "必要指标无效或日期不一致", "fatal": True})
            continue
        # 使用乘法边界避免100/102附近的浮点差异改变2%的定义。
        if abs(values["daily_close"] - row["close"]) > row["close"] * 0.02 + 1e-10:
            result.issues.append(
                {"ticker": ticker, "reason": "Yahoo与TradingView同日收盘偏差超过2%", "fatal": True}
            )
            continue
        counts["同日价格与指标有效"] += 1
        if values["dollar_volume20"] <= LIQUIDITY_MIN:
            result.issues.append(
                {"ticker": ticker, "reason": "20日平均每日成交额不大于5000万美元", "fatal": False}
            )
            continue
        counts["成交额达标"] += 1
        threshold = config.adr_min
        if adr_required and values["adr20"] < threshold:
            result.issues.append({"ticker": ticker, "reason": f"ADR20低于{threshold:g}%", "fatal": False})
            continue
        counts[adr_stage] += 1
        record = {
            "ticker": ticker,
            "rank": int(row["rank"]),
            "return_pct": float(row["return_pct"]),
            "market_cap": None if pd.isna(row["market_cap"]) else float(row["market_cap"]),
            "sector": str(row["sector"]) if pd.notna(row.get("sector")) else "",
            "industry": str(row["industry"]) if pd.notna(row.get("industry")) else "",
            "sector_key": row.get("sector_key") if pd.notna(row.get("sector_key")) else None,
            **values,
        }
        if isinstance(config, MomentumConfig):
            setup = values.get("trend_setup")
            if setup is None or setup.get("setup") != config.setup:
                result.issues.append({"ticker": ticker, "reason": "当前情形的均线指标未提供", "fatal": True})
                continue
            if not setup["matched"]:
                result.issues.append({"ticker": ticker, "reason": setup["reason"], "fatal": False})
                continue
            record["structure"] = setup["label"]
        else:
            if ticker not in histories:
                result.issues.append({"ticker": ticker, "reason": "整理识别所需日线未提供", "fatal": True})
                continue
            pattern = analyze_consolidation(histories[ticker], config)
            if not pattern["matched"]:
                result.issues.append({"ticker": ticker, "reason": pattern["reason"], "fatal": False})
                continue
            pattern["mother_id"] = f"{ticker}@{pattern['anchor_date']}"
            record["consolidation"] = pattern
            label = pattern["phase"] if pattern["status"] == "整理中" else pattern["status"]
            record["structure"] = f"{label}·{values['structure']}"
        counts["价格或整理规则通过"] += 1
        result.stocks.append(record)
    result.stages.extend({"step": k, "remaining": v} for k, v in counts.items())
    result.metadata["matched_count"] = len(result.stocks)
    if config.max_results is not None:
        result.stocks = result.stocks[: config.max_results]
        result.stages.append({"step": "最终只数上限", "remaining": len(result.stocks)})
    return result
