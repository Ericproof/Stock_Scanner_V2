"""11个一级板块；Yahoo原生分类，不把TradingView的FactSet行业强行合并。"""

# key用于持久化；中文为界面名称，英文为Yahoo EquityQuery原生枚举。
SECTORS = {
    "technology": ("信息技术", "Technology"),
    "communication-services": ("通信服务", "Communication Services"),
    "consumer-cyclical": ("可选消费", "Consumer Cyclical"),
    "consumer-defensive": ("必需消费", "Consumer Defensive"),
    "healthcare": ("医疗保健", "Healthcare"),
    "financial-services": ("金融", "Financial Services"),
    "industrials": ("工业", "Industrials"),
    "basic-materials": ("原材料", "Basic Materials"),
    "energy": ("能源", "Energy"),
    "utilities": ("公用事业", "Utilities"),
    "real-estate": ("房地产", "Real Estate"),
}


def sector_label(key):
    chinese, english = SECTORS[key]
    return f"{chinese} · {english}"
