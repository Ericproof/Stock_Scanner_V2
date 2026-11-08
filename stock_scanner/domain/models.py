"""显式配置及结果契约；阈值比较由领域规则集中处理。"""

from dataclasses import asdict, dataclass, field
from datetime import date
from math import isfinite
from typing import ClassVar

from .sectors import SECTORS

RULE_VERSION = "rewrite-2026-11-01-v1"
MOMENTUM_RULE_VERSION = "ema-setups-2026-11-03-v2"
SETUPS = {"midterm": "中期多头", "shortterm": "短期紧绷动态区"}
PERIOD_MONTHS = {"1M": 1, "3M": 3, "6M": 6}
LIQUIDITY_MIN = 50_000_000
ADR_MIN = 3.5
HISTORY_SESSIONS = 320  # 两个页面固定相同的 EMA 输入窗口，而非使用任意长度缓存。


def finite_number(value, name, low=0, high=float("inf")):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{name}必须为数值")
    if not isfinite(value) or not low <= value <= high:
        raise ValueError(f"{name}超出有效范围")


@dataclass(frozen=True)
class CommonConfig:
    period: str = "3M"
    min_market_cap: float = 10_000_000_000
    max_results: int | None = None

    def __post_init__(self):
        if self.period not in PERIOD_MONTHS:
            raise ValueError("涨幅周期须为1M、3M或6M")
        finite_number(self.min_market_cap, "市值")
        if 0 < self.min_market_cap < 100_000_000:
            raise ValueError("启用市值条件时下限至少1亿美元")
        if self.max_results is not None and (type(self.max_results) is not int or self.max_results < 1):
            raise ValueError("数量上限须为正整数或None")

    def payload(self):
        return {"mode": self.mode, **asdict(self)}


@dataclass(frozen=True)
class MomentumConfig(CommonConfig):
    mode: ClassVar[str] = "momentum"
    top_percent: int = 10
    setup: str = "midterm"
    trend_lookback: int = 20
    near_pct: float = 2
    reclaim_days: int = 3
    sector: str | None = None
    adr_min: float = ADR_MIN
    top_percent_enabled: bool = True

    def __post_init__(self):
        super().__post_init__()
        finite_number(self.adr_min, "ADR20最低值", 0, 100)
        if type(self.top_percent_enabled) is not bool:
            raise ValueError("涨幅排名筛选开关须为布尔值")
        if type(self.top_percent) is not int or not 1 <= self.top_percent <= 10:
            raise ValueError("全市场涨幅范围须为前1%至前10%的整数档位")
        if self.sector is not None:
            if self.sector not in SECTORS:
                raise ValueError("须选择11个一级板块之一")
            if self.top_percent != 10:
                raise ValueError("板块扫描固定取板块内涨幅前10%")
        if self.setup not in SETUPS:
            raise ValueError("扫描情形须为中期多头或短期动态区")
        if type(self.trend_lookback) is not int or not 2 <= self.trend_lookback <= 60:
            raise ValueError("中期观察周期须为2至60个交易日")
        finite_number(self.near_pct, "贴合距离", 0.01, 20)
        if type(self.reclaim_days) is not int or not 1 <= self.reclaim_days <= 10:
            raise ValueError("重新站上窗口须为1至10个交易日")

    @property
    def result_scope(self):
        if self.sector is not None:
            return f"momentum:sector:{self.sector}:{self.setup}"
        return f"momentum:{self.setup}"


@dataclass(frozen=True)
class ConsolidationConfig(CommonConfig):
    mode: ClassVar[str] = "consolidation"
    adr_enabled: bool = False
    adr_min: float = ADR_MIN
    rally20_min: float = 15
    rally60_min: float = 20
    min_days: int = 3
    max_days: int = 80
    range_max: float = 15
    drift_max: float = 6
    drawdown_max: float | None = 35

    def __post_init__(self):
        super().__post_init__()
        if type(self.adr_enabled) is not bool:
            raise ValueError("ADR开关须为布尔值")
        for name in ("adr_min", "rally20_min", "rally60_min", "range_max", "drift_max"):
            finite_number(getattr(self, name), name, low=0.01)
        if self.drawdown_max is not None:
            finite_number(self.drawdown_max, "回撤上限", low=0.01, high=100)
        if (
            type(self.min_days) is not int
            or type(self.max_days) is not int
            or not 3 <= self.min_days <= self.max_days <= 126
        ):
            raise ValueError("整理天数须满足3≤最短≤最长≤126")


def config_from_payload(payload):
    data = dict(payload)
    mode = data.pop("mode")
    cls = {"momentum": MomentumConfig, "consolidation": ConsolidationConfig}[mode]
    return cls(**data)


@dataclass
class ScanResult:
    as_of: date
    config: CommonConfig
    stocks: list[dict] = field(default_factory=list)
    issues: list[dict] = field(default_factory=list)
    stages: list[dict] = field(default_factory=list)
    metadata: dict = field(default_factory=dict)

    @property
    def complete(self):
        return not any(issue.get("fatal", False) for issue in self.issues)

    def payload(self):
        return {
            "version": MOMENTUM_RULE_VERSION if self.config.mode == "momentum" else RULE_VERSION,
            "as_of": self.as_of.isoformat(),
            "config": self.config.payload(),
            "stocks": self.stocks,
            "issues": self.issues,
            "stages": self.stages,
            "metadata": self.metadata,
        }

    @classmethod
    def from_payload(cls, data):
        # 先检查版本，再解析配置，避免旧占比参数删除后产生TypeError或误载旧结果。
        expected = MOMENTUM_RULE_VERSION if data["config"].get("mode") == "momentum" else RULE_VERSION
        if data.get("version") != expected:
            raise ValueError("保存结果属于其他规则版本，请重新扫描")
        config = config_from_payload(data["config"])
        return cls(
            date.fromisoformat(data["as_of"]),
            config,
            data["stocks"],
            data["issues"],
            data["stages"],
            data["metadata"],
        )


class DataProblem(ValueError):
    """expected=True 表示已知历史不足；其余异常使扫描标为部分覆盖。"""

    def __init__(self, message, *, expected=False):
        super().__init__(message)
        self.expected = expected
