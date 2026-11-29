"""Canonical definitions of the 11 Yahoo Finance primary equity sectors.

Maps stable slug keys used in cache persistence to `(Chinese UI label, Yahoo EquityQuery name)`
tuples without forcing TradingView's FactSet industries into an approximate sector table.
"""

# Keys are persisted in cache; values hold (Chinese display label, Yahoo EquityQuery sector enum).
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
    """Format a sector key as a bilingual `'Chinese · English'` display string."""
    chinese, english = SECTORS[key]
    return f"{chinese} · {english}"
