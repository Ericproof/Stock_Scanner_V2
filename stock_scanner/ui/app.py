"""全市场与11板块独立扫描；共享两种递进均线条件。"""

import os
from pathlib import Path

import pandas as pd
import streamlit as st

from ..application import scanner
from ..domain.calendar import market_window
from ..domain.models import SETUPS, MomentumConfig
from ..domain.sectors import SECTORS, sector_label
from .tables import csv_bytes, result_table

PAGES = {"中期多头": "midterm", "短期紧绷动态区": "shortterm"}


def _consume_force(scope):
    # 表单回调先消费本次刷新意图，随后立即取消勾选，避免切页重复下载。
    st.session_state[f"{scope}:force_once"] = st.session_state.get(f"{scope}:force", False)
    st.session_state[f"{scope}:force"] = False


def controls(saved):
    scope = saved.result_scope
    with st.sidebar.form(f"controls:{scope}"):
        st.markdown("**01 · 基础条件**")
        enabled = st.checkbox("启用市值条件", value=saved.min_market_cap > 0, key=f"{scope}:cap_on")
        cap = st.number_input(
            "最低市值（亿美元）",
            min_value=1.0,
            value=saved.min_market_cap / 1e8 if saved.min_market_cap else 100.0,
            step=10.0,
            key=f"{scope}:cap",
        )
        period = st.radio(
            "涨幅周期",
            ["1M", "3M", "6M"],
            index=["1M", "3M", "6M"].index(saved.period),
            format_func=lambda v: f"{v[:-1]}个月",
            horizontal=True,
            key=f"{scope}:period",
        )
        top_percent_enabled = st.toggle(
            "启用涨幅排名筛选",
            value=saved.top_percent_enabled,
            key=f"{scope}:top_percent_enabled",
            help="开启时按下方涨幅范围截取候选；关闭时全部有效股票进入后续筛选，仍按涨幅降序排列。点击「开始扫描」生效。",
        )
        if saved.sector is None:
            percent = st.slider("全市场涨幅前 (%)", 1, 10, saved.top_percent, 1, key=f"{scope}:percent")
            st.caption("开启时先取全市场排名范围；关闭时不限制涨幅名次。随后筛市值及均线。")
        else:
            percent = 10
            st.markdown("**板块内涨幅前 10%**")
            st.caption("开启时先取板块内排名前10%，落选不递补；关闭时筛选整个所选板块。")
        adr_min = st.number_input(
            "ADR20最低值 (%)",
            min_value=0.0,
            max_value=100.0,
            value=float(saved.adr_min),
            step=0.5,
            key=f"{scope}:adr_min",
            help="筛选ADR20大于或等于此百分比的股票；默认3.5%。",
        )
        st.caption("20日平均每日成交额估算 > 5000万美元。")
        st.markdown("**02 · 中期多头硬门槛**")
        st.caption("EMA50 > EMA150；两线斜率向上且相对间距扩大；当前收盘 > EMA50。")
        lookback = st.number_input(
            "中期观察周期（交易日）", 2, 60, saved.trend_lookback, key=f"{scope}:lookback"
        )
        near, reclaim = saved.near_pct, saved.reclaim_days
        if saved.setup == "shortterm":
            st.markdown("**03 · 短期紧绷动态区**")
            st.caption("须先通过上述中期门槛，且EMA10、EMA20均高于EMA50。再满足贴合或近期重新站上。")
            near = st.number_input(
                "价格距两条短均线各不超过 (%)",
                0.1,
                20.0,
                float(saved.near_pct),
                step=0.5,
                key=f"{scope}:near",
            )
            reclaim = st.number_input(
                "重新站上观察窗口（交易日）", 1, 10, saved.reclaim_days, key=f"{scope}:reclaim"
            )
            st.caption("贴合按两线各自±距离判断；重新站上须从未同时在两线上方，转为同时在上方并保持至今。")
        with st.expander("结果数量"):
            limit_on = st.checkbox(
                "限制最终只数", value=saved.max_results is not None, key=f"{scope}:limit_on"
            )
            limit = st.number_input(
                "最多保留股票数", min_value=1, value=saved.max_results or 100, key=f"{scope}:limit"
            )
        st.checkbox(
            "重新获取行情",
            value=False,
            key=f"{scope}:force",
            help="仅下一次扫描绕过行情缓存；盘中仍只读取完整日快照。",
        )
        submitted = st.form_submit_button(
            "开始扫描", type="primary", width="stretch", on_click=_consume_force, args=(scope,)
        )
    if not submitted:
        return None, False
    return MomentumConfig(
        period=period,
        min_market_cap=cap * 1e8 if enabled else 0,
        max_results=int(limit) if limit_on else None,
        top_percent=percent,
        top_percent_enabled=top_percent_enabled,
        setup=saved.setup,
        trend_lookback=int(lookback),
        near_pct=near,
        reclaim_days=int(reclaim),
        sector=saved.sector,
        adr_min=adr_min,
    ), st.session_state.pop(f"{scope}:force_once", False)


def show_details(stocks, *, sector=None):
    if not stocks:
        return
    with st.expander("个股详情与实际筛选值"):
        ticker = st.selectbox("查看股票", [item["ticker"] for item in stocks])
        item = next(item for item in stocks if item["ticker"] == ticker)
        columns = st.columns(4)
        columns[0].metric("收盘价", f"{item['daily_close']:.2f}")
        columns[1].metric("EMA50", f"{item['ema50']:.2f}" if item.get("ema50") is not None else "未提供")
        columns[2].metric("ADR20", f"{item['adr20']:.2f}%")
        columns[3].metric("20日平均成交额", f"{item['dollar_volume20'] / 1e6:,.1f} 百万美元")
        rank_label = "板块内名次" if sector else "全市场名次"
        st.caption(f"{rank_label}：{item['rank']} · {item['structure']} · 数据日期：{item['daily_date']}")
        if item.get("market_cap") is not None:
            st.caption(f"实际市值：{item['market_cap'] / 1e8:,.2f} 亿美元")
        trend = item.get("trend_setup", {})
        mid = trend.get("midterm", trend)
        if "ema150" in mid:
            st.write(f"EMA50 {mid['ema50']:.2f} > EMA150 {mid['ema150']:.2f}。")
            st.caption(f"参考：观察期收盘在EMA50上方占比 {mid['above50_pct']:.1f}%（不参与筛选）。")
            st.write(
                f"EMA50斜率 {mid['ema50_slope_pct']:.4f}%/日；"
                f"EMA150斜率 {mid['ema150_slope_pct']:.4f}%/日；"
                f"两线相对间距变化 {mid['gap_change_pp']:+.3f} 个百分点。"
            )
        if "distance10_pct" in trend:
            st.write(
                f"收盘距EMA10 {trend['distance10_pct']:+.2f}%；距EMA20 {trend['distance20_pct']:+.2f}%。"
            )
            st.caption(f"重新站上日期：{trend['reclaimed_date'] or '观察窗口内无重新站上'}")
        st.caption("斜率由窗口全部均线值回归计算；收盘占比仅供看图参考，不设门槛。")


def show_result(result):
    cfg = result.config
    if not result.complete:
        st.warning("本次为部分覆盖：有行情未能核验，具体原因见「筛选过程」。已有完整结果不会被覆盖。")
    cap = f"市值≥{cfg.min_market_cap / 1e8:g}亿美元" if cfg.min_market_cap else "市值条件关闭"
    if cfg.top_percent_enabled:
        rank_scope = f"{sector_label(cfg.sector)} · 板块内前10%" if cfg.sector else f"全市场前{cfg.top_percent}%"
    else:
        rank_scope = f"{sector_label(cfg.sector) if cfg.sector else '全市场'} · 涨幅排名筛选关闭"
    st.caption(
        f"本次结果参数：{SETUPS[cfg.setup]} · {cfg.period[:-1]}个月 · {rank_scope} · "
        f"{cap} · ADR20≥{cfg.adr_min:g}% · 数据日期 {result.as_of}"
    )
    if cfg.sector:
        st.caption("板块采用Yahoo Finance的11类原生分类；成员为查询时分类，涨幅仍使用同日TradingView快照。")
    st.caption(f"均线方向与发散观察周期：{cfg.trend_lookback}日。")
    if cfg.setup == "shortterm":
        st.caption(f"短期附加条件：贴合距离±{cfg.near_pct:g}%，或最近{cfg.reclaim_days}日重新站上并保持。")
    columns = st.columns(3)
    columns[0].metric("保留股票", len(result.stocks))
    columns[1].metric(
        "板块内排名基数" if cfg.sector else "全市场排名基数", result.metadata.get("rank_base", 0)
    )
    columns[2].metric(
        "日线已核验",
        f"{result.metadata.get('history_covered', 0)}/{result.metadata.get('history_requested', 0)}",
    )
    tabs = st.tabs(["筛选结果", "筛选过程", "数据检查"])
    with tabs[0]:
        table = result_table(result.stocks, cfg.period)
        st.dataframe(
            table,
            hide_index=True,
            width="stretch",
            column_config={
                "图表": st.column_config.LinkColumn("图表", display_text="TradingView ↗"),
                f"{cfg.period[:-1]}个月涨幅(%)": st.column_config.NumberColumn(format="%.2f%%"),
            },
        )
        if not result.stocks:
            st.info("当前没有匹配股票，可在筛选过程查看未通过的硬门槛。")
        st.download_button(
            "导出本次全部结果 CSV",
            csv_bytes(table),
            file_name=f"{cfg.sector + '-' if cfg.sector else ''}{cfg.setup}-{result.as_of}.csv",
            mime="text/csv",
        )
        show_details(result.stocks, sector=cfg.sector)
    with tabs[1]:
        st.dataframe(
            pd.DataFrame(result.stages).rename(columns={"step": "步骤", "remaining": "剩余股票"}),
            hide_index=True,
            width="stretch",
        )
        if result.issues:
            st.dataframe(
                pd.DataFrame(result.issues).rename(
                    columns={"ticker": "股票代码", "reason": "原因", "fatal": "影响完整性"}
                ),
                hide_index=True,
                width="stretch",
            )
    with tabs[2]:
        st.caption("ADR20为20日平均高低价差÷最新收盘价；成交额为收盘价×成交量的20日平均估算。")
        st.json({"实际配置": cfg.payload(), "覆盖完整": result.complete, **result.metadata}, expanded=False)
        st.caption("默认20日、2%及3日为初始量化口径，可调整；尚未完成样本校准或收益回测。")


def main(*, area="market"):
    st.set_page_config(
        page_title="板块扫描" if area == "sector" else "全市场扫描", page_icon="◈", layout="wide"
    )
    st.markdown(
        f"<style>{Path(__file__).with_name('styles.css').read_text()}</style>", unsafe_allow_html=True
    )
    st.sidebar.markdown("## ◈ 趋势扫描器")
    st.sidebar.caption("MIDTERM → SHORTTERM")
    sector = None
    if area == "sector":
        page = "板块扫描"
        sector = st.sidebar.selectbox(
            "一级板块（11选1）", list(SECTORS), format_func=sector_label, key="sector:selection"
        )
        setup = st.sidebar.radio("板块筛选情形", list(SETUPS), format_func=SETUPS.get, key="sector:setup")
    else:
        page = st.sidebar.radio("页面", list(PAGES), key="page")
        setup = PAGES[page]
    default_config = MomentumConfig(setup=setup, sector=sector)
    scope = default_config.result_scope
    cache_dir = os.environ.get("STOCK_SCANNER_CACHE_DIR", ".cache/stock_scanner")
    result_key = f"result:{scope}"
    if result_key not in st.session_state:
        try:
            st.session_state[result_key] = scanner.last_result(
                "momentum", setup=setup, sector=sector, cache_dir=cache_dir
            )
        except (ValueError, OSError) as error:
            st.warning(str(error))
            st.session_state[result_key] = None
    result = st.session_state[result_key]
    saved = st.session_state.get(f"config:{scope}") or (result.config if result else default_config)
    st.title(page)
    if sector:
        st.subheader(sector_label(sector))
        st.caption(f"{SETUPS[setup]} · 可选启用板块内涨幅前10%筛选，再执行市值、ADR及均线条件。")
    st.caption(
        "扫描EMA50/150向上发散、当前收盘高于EMA50的股票。"
        if setup == "midterm"
        else "先通过中期多头全部门槛，再找贴合或重新站上EMA10/20的动态区。"
    )
    try:
        request, force = controls(saved)
    except ValueError as error:
        st.error(str(error))
        request, force = None, False
    window = market_window()
    st.sidebar.divider()
    st.sidebar.caption(f"最近完整美股交易日：{window.as_of}")
    if not window.can_refresh:
        st.sidebar.caption("盘中使用该日已缓存的完整快照。")
    if request:
        st.session_state[f"config:{scope}"] = request
        progress = st.progress(0, text="准备扫描")
        try:
            result = scanner.scan(
                request,
                cache_dir=cache_dir,
                force=force,
                progress=lambda value, text: progress.progress(value, text=text),
            )
            st.session_state[result_key] = result
        except Exception as error:
            st.error(f"扫描未完成：{error}")
        finally:
            progress.empty()
    if result is None:
        st.info("选择左侧条件后点击「开始扫描」。已有同日行情将共享复用。")
        st.write("在相同排名范围和基础参数下，短期动态区是中期多头结果的进一步筛选。")
    else:
        show_result(result)
        if not result.complete and st.button("查看最近完整结果"):
            try:
                complete = scanner.last_result(
                    "momentum", setup=setup, sector=sector, cache_dir=cache_dir, complete_only=True
                )
            except ValueError:
                complete = None  # 旧规则完整结果仍保留，但不能作为当前规则的结果展示。
            if complete is None:
                st.info("该页尚无完整结果。")
            else:
                st.session_state[result_key] = complete
                st.session_state[f"config:{scope}"] = complete.config
                st.rerun()
