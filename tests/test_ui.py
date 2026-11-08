import io
from pathlib import Path

import pandas as pd
from streamlit.testing.v1 import AppTest

from stock_scanner.application import scanner
from stock_scanner.domain.models import ScanResult
from stock_scanner.domain.sectors import SECTORS, sector_label
from stock_scanner.ui.tables import csv_bytes, result_table


def test_five_columns_csv_preserves_code_and_sanitizes_text():
    table = result_table(
        [
            {
                "ticker": "NYSE:BRK.B",
                "structure": "多头",
                "return_pct": -2.5,
                "sector": "=HYPERLINK(1)",
                "industry": "",
            }
        ],
        "3M",
    )
    assert len(table.columns) == 5
    assert "NYSE%3ABRK.B" in table.iloc[0]["图表"]
    decoded = pd.read_csv(io.BytesIO(csv_bytes(table)))
    assert decoded.iloc[0]["股票代码"] == "NYSE:BRK.B"
    assert decoded.iloc[0]["行业板块"].startswith("'=")
    assert decoded.iloc[0]["3个月涨幅(%)"] == -2.5


def test_both_pages_scan_and_config_isolation(tmp_path, monkeypatch, as_of, make_metrics):
    monkeypatch.setenv("STOCK_SCANNER_CACHE_DIR", str(tmp_path))
    calls = []

    def fake_scan(config, **kwargs):
        calls.append((config, kwargs["force"]))
        values = make_metrics(["NASDAQ:AAPL"])["NASDAQ:AAPL"]
        stock = {
            "ticker": "NASDAQ:AAPL",
            "rank": 1,
            "return_pct": 15,
            "sector": "Technology services",
            **values,
        }
        stock["trend_setup"]["setup"] = config.setup
        return ScanResult(as_of, config, stocks=[stock], metadata={"rank_base": 100})

    monkeypatch.setattr(scanner, "scan", fake_scan)
    app = AppTest.from_file(Path(__file__).resolve().parents[1] / "app.py").run(timeout=20)
    assert not app.exception and app.title[0].value == "中期多头"
    assert not any("上方至少" in x.label for x in app.number_input)
    app.slider[0].set_value(3)
    assert app.toggle[0].value is True
    app.toggle[0].set_value(False)
    next(x for x in app.checkbox if x.label == "重新获取行情").check()
    next(x for x in app.button if x.label == "开始扫描").click().run(timeout=20)
    assert not app.exception
    assert calls[-1][0].top_percent == 3 and calls[-1][1] is True
    assert calls[-1][0].top_percent_enabled is False
    assert "涨幅排名筛选关闭" in " ".join(x.value for x in app.caption)
    assert next(x for x in app.checkbox if x.label == "重新获取行情").value is False
    assert len(app.dataframe[0].value.columns) == 5
    app.sidebar.radio[0].set_value("短期紧绷动态区").run(timeout=20)
    assert app.title[0].value == "短期紧绷动态区"
    assert app.toggle[0].value is True
    assert not any(x.label == "启用整理页ADR20条件" for x in app.checkbox)
    next(x for x in app.button if x.label == "开始扫描").click().run(timeout=20)
    assert not app.exception and calls[-1][0].setup == "shortterm"
    assert calls[-1][0].trend_lookback == 20
    assert not any("上方至少" in x.label for x in app.number_input)
    assert "above50_min_pct" not in calls[-1][0].payload()
    assert calls[-1][0].near_pct == 2 and calls[-1][0].reclaim_days == 3
    app.sidebar.radio[0].set_value("中期多头").run(timeout=20)
    assert not app.exception and app.slider[0].value == 3
    assert app.toggle[0].value is False
    app.toggle[0].set_value(True)
    next(x for x in app.button if x.label == "开始扫描").click().run(timeout=20)
    assert not app.exception and calls[-1][0].top_percent_enabled is True
    assert calls[-1][0].top_percent == 3
    assert "前3%" in " ".join(x.value for x in app.caption)


def test_sector_page_selection_scan_and_state_isolation(tmp_path, monkeypatch, as_of, make_metrics):
    monkeypatch.setenv("STOCK_SCANNER_CACHE_DIR", str(tmp_path))
    calls = []

    def fake_scan(config, **kwargs):
        calls.append(config)
        stock = {
            "ticker": "NASDAQ:TEST",
            "rank": 2,
            "return_pct": 20,
            "sector_key": config.sector,
            "sector": "Technology services",
            **make_metrics(["NASDAQ:TEST"])["NASDAQ:TEST"],
        }
        return ScanResult(as_of, config, stocks=[stock], metadata={"rank_base": 21})

    monkeypatch.setattr(scanner, "scan", fake_scan)
    app = AppTest.from_file(Path(__file__).resolve().parents[1] / "app.py").run(timeout=20)
    assert "板块扫描" not in app.sidebar.radio[0].options
    app.slider[0].set_value(3)
    next(x for x in app.number_input if x.label == "ADR20最低值 (%)").set_value(4.0)
    next(x for x in app.button if x.label == "开始扫描").click().run(timeout=20)
    assert calls[-1].adr_min == 4.0
    app.switch_page("stock_scanner/ui/pages/sectors.py").run(timeout=20)
    assert not app.exception and len(app.slider) == 0
    assert app.title[0].value == "板块扫描"
    selector = next(x for x in app.selectbox if x.label == "一级板块（11选1）")
    assert len(selector.options) == len(SECTORS) == 11
    selector.set_value("energy").run(timeout=20)
    assert app.toggle[0].value is True
    app.toggle[0].set_value(False)
    next(x for x in app.number_input if x.label == "中期观察周期（交易日）").set_value(25)
    next(x for x in app.number_input if x.label == "ADR20最低值 (%)").set_value(2.0)
    next(x for x in app.button if x.label == "开始扫描").click().run(timeout=20)
    assert not app.exception
    assert calls[-1].sector == "energy" and calls[-1].top_percent == 10
    assert calls[-1].top_percent_enabled is False
    assert f"{sector_label('energy')} · 涨幅排名筛选关闭" in " ".join(x.value for x in app.caption)
    assert calls[-1].trend_lookback == 25
    assert calls[-1].adr_min == 2.0
    assert "ADR20≥2%" in " ".join(x.value for x in app.caption)
    assert "板块内排名基数" in [x.label for x in app.metric]
    assert app.dataframe[0].value.iloc[0]["行业板块"] == "能源"
    assert any("板块内名次：2" in x.value for x in app.caption)
    next(x for x in app.selectbox if x.label == "一级板块（11选1）").set_value("technology").run(timeout=20)
    assert not app.exception and len(app.dataframe) == 0
    assert app.toggle[0].value is True
    assert next(x for x in app.number_input if x.label == "ADR20最低值 (%)").value == 3.5
    next(x for x in app.radio if x.label == "板块筛选情形").set_value("shortterm").run(timeout=20)
    next(x for x in app.button if x.label == "开始扫描").click().run(timeout=20)
    assert calls[-1].sector == "technology" and calls[-1].setup == "shortterm"
    assert calls[-1].top_percent_enabled is True
    app.switch_page("stock_scanner/ui/pages/market.py").run(timeout=20)
    assert not app.exception and app.slider[0].value == 3
    assert app.toggle[0].value is True
    assert next(x for x in app.number_input if x.label == "ADR20最低值 (%)").value == 4.0
    assert "全市场排名基数" in [x.label for x in app.metric]
    app.switch_page("stock_scanner/ui/pages/sectors.py").run(timeout=20)
    next(x for x in app.selectbox if x.label == "一级板块（11选1）").set_value("energy").run(timeout=20)
    next(x for x in app.radio if x.label == "板块筛选情形").set_value("midterm").run(timeout=20)
    assert not app.exception
    assert app.toggle[0].value is False
    assert next(x for x in app.number_input if x.label == "中期观察周期（交易日）").value == 25
    assert next(x for x in app.number_input if x.label == "ADR20最低值 (%)").value == 2.0
    assert "能源" in app.dataframe[0].value.iloc[0]["行业板块"]
