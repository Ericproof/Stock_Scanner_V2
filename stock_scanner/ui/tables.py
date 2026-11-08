"""屏幕与CSV共享五列契约；导出保留完整交易所代码。"""

from urllib.parse import quote

import pandas as pd

from ..domain.sectors import SECTORS as PRIMARY_SECTORS

SECTORS = {
    "Technology services": "科技服务",
    "Electronic technology": "电子科技",
    "Finance": "金融",
    "Health technology": "医疗科技",
    "Health services": "医疗服务",
    "Consumer services": "消费服务",
    "Retail trade": "零售",
    "Energy minerals": "能源",
    "Producer manufacturing": "制造",
    "Consumer durables": "耐用消费品",
    "Consumer non-durables": "非耐用消费品",
    "Utilities": "公用事业",
    "Process industries": "加工工业",
    "Non-energy minerals": "非能源矿业",
    "Transportation": "运输",
    "Communications": "通信",
    "Industrial services": "工业服务",
}


SECTORS = {key.casefold(): value for key, value in SECTORS.items()}


def text_value(value):
    return str(value) if value is not None and pd.notna(value) else ""


def result_table(stocks, period):
    columns = ["股票代码", "均线结构", f"{period[:-1]}个月涨幅(%)", "行业板块", "图表"]
    records = []
    for item in stocks:
        sector = text_value(item.get("sector"))
        industry = text_value(item.get("industry"))
        sector = SECTORS.get(sector.casefold(), sector)
        if item.get("sector_key") in PRIMARY_SECTORS:
            sector = PRIMARY_SECTORS[item["sector_key"]][0]
        records.append(
            [
                item["ticker"],
                item["structure"],
                item["return_pct"],
                " / ".join(v for v in (sector, industry) if v) or "未提供",
                f"https://www.tradingview.com/chart/?symbol={quote(item['ticker'], safe='')}",
            ]
        )
    return pd.DataFrame(records, columns=columns)


def csv_bytes(table):
    safe = table.copy()
    # 不可信公司/行业文字可能被Excel当作公式；数值涨幅仍保留为数值。
    for column in safe.select_dtypes(include=["object", "string"]).columns:
        safe[column] = safe[column].map(
            lambda value: (
                "'" + value
                if isinstance(value, str)
                and value.lstrip().startswith(("=", "+", "-", "@", "\t", "\r", "\n"))
                else value
            )
        )
    return safe.to_csv(index=False).encode("utf-8-sig")
