"""Core domain constants, scan configuration, result serialization, and data exceptions.

Defines `UptrendConfig` (validated scan parameters and cache scope key), `ScanResult`
(versioned JSON persistence with backwards-compatible loading from the prior rule
version), and `DataProblem` (distinguishing expected exclusions from fatal data issues).
"""

from dataclasses import asdict, dataclass, field
from datetime import date
from math import isfinite

from .sectors import SECTORS

HISTORY_SESSIONS = 1008
RULE_VERSION = "uptrend-2026-11-26-v1"
PREVIOUS_RULE_VERSION = "uptrend-2026-11-25-v1"
UPTREND_GROUPS = {"confirmed": "上升趋势", "early": "接近启动"}
MARKET_RETURN_PERIODS = ("1d", "1w", "1m", "3m", "6m", "1y")
USD_PER_CAP_UNIT = 100_000_000
INDUSTRY_MIN_CAP_USD = 5_000_000_000


@dataclass(frozen=True)
class UptrendConfig:
    """Validated screening configuration for a market, sector, or industry trend scan."""

    groups: tuple[str, ...] = ("confirmed", "early")
    sector: str | None = None
    near_high_enabled: bool = False
    outperform_spy: bool = True
    min_market_cap_usd: float = 0
    industry: str | None = None

    def __post_init__(self):
        if (
            not isinstance(self.groups, (tuple, list))
            or not self.groups
            or any(not isinstance(group, str) or group not in UPTREND_GROUPS for group in self.groups)
            or len(set(self.groups)) != len(self.groups)
        ):
            raise ValueError("至少选择一个有效的候选类型，且不能重复")
        object.__setattr__(self, "groups", tuple(key for key in UPTREND_GROUPS if key in self.groups))
        if self.sector is not None and self.sector not in SECTORS:
            raise ValueError("须选择11个一级板块之一")
        if self.industry is not None and (
            not isinstance(self.industry, str) or not self.industry.strip() or self.sector is not None
        ):
            raise ValueError("须选择一个有效的行业")
        if type(self.near_high_enabled) is not bool or type(self.outperform_spy) is not bool:
            raise ValueError("筛选开关须为布尔值")
        cap = self.min_market_cap_usd
        if type(cap) not in (int, float) or not isfinite(cap) or cap < 0:
            raise ValueError("最低市值须为非负数字")
        if self.industry is not None and cap < INDUSTRY_MIN_CAP_USD:
            object.__setattr__(self, "min_market_cap_usd", INDUSTRY_MIN_CAP_USD)

    @property
    def result_scope(self):
        """Return the cache namespace key isolating market, sector, and industry scan results."""
        if self.industry is not None:
            return f"uptrend:industry:{self.industry}"
        return f"uptrend:sector:{self.sector}" if self.sector else "uptrend:market"


@dataclass
class ScanResult:
    """Container for a scan's surviving stocks, funnel stages, data issues, and metadata."""

    as_of: date
    config: UptrendConfig
    stocks: list[dict] = field(default_factory=list)
    issues: list[dict] = field(default_factory=list)
    stages: list[dict] = field(default_factory=list)
    metadata: dict = field(default_factory=dict)

    @property
    def complete(self):
        """True when no fatal data/provider issues degraded coverage during the scan."""
        return not any(issue.get("fatal", False) for issue in self.issues)

    def payload(self):
        """Convert this scan result into a versioned JSON-serializable dictionary."""
        return {
            "version": RULE_VERSION,
            "as_of": self.as_of.isoformat(),
            "config": asdict(self.config),
            "stocks": self.stocks,
            "issues": self.issues,
            "stages": self.stages,
            "metadata": self.metadata,
        }

    @classmethod
    def from_payload(cls, data):
        """Reconstruct a `ScanResult` from cached JSON, migrating legacy display fields if needed."""
        version = data.get("version")
        if version not in (RULE_VERSION, PREVIOUS_RULE_VERSION):
            raise ValueError("保存结果属于其他规则版本，请重新扫描")
        stocks, stages, metadata = data["stocks"], data["stages"], data["metadata"]
        if version == PREVIOUS_RULE_VERSION:
            # Candidate and RS rules are unchanged; only strip/rename obsolete display fields.
            step_labels = {"四阶段已判定": "日线已核验", "阶段符合所选候选类型": "符合所选趋势类型"}
            stocks = [{key: value for key, value in row.items() if key != "phase"} for row in stocks]
            stages = [{**row, "step": step_labels.get(row["step"], row["step"])} for row in stages]
            metadata = {key: value for key, value in metadata.items() if key != "phase_counts"}
        return cls(
            date.fromisoformat(data["as_of"]),
            UptrendConfig(**data["config"]),
            stocks,
            data["issues"],
            stages,
            metadata,
        )


class DataProblem(ValueError):
    """Domain/data error where `expected=True` marks normal exclusions (e.g., short IPO history)."""

    def __init__(self, message, *, expected=False):
        super().__init__(message)
        self.expected = expected
