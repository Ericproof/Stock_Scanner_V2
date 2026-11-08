"""盘后选股器；导入公共配置时不启动页面或请求网络。"""

from .domain.models import ConsolidationConfig, MomentumConfig

__all__ = ["MomentumConfig", "ConsolidationConfig"]
