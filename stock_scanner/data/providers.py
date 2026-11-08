"""TradingView全市场快照与Yahoo日线；只在用户扫描时请求网络。"""

import time
from datetime import date, datetime, timedelta, timezone
from io import StringIO

import pandas as pd
import yfinance as yf
from tradingview_screener import Query, col

from ..domain.calendar import NEW_YORK, schedule, sessions
from ..domain.metrics import normalize_bars
from ..domain.models import HISTORY_SESSIONS, DataProblem
from ..domain.sectors import SECTORS

TV_FIELDS = [
    "name",
    "description",
    "exchange",
    "currency",
    "type",
    "typespecs",
    "market_cap_basic",
    "close",
    "Perf.1M",
    "Perf.3M",
    "Perf.6M",
    "first_bar_time",
    "time",
    "sector",
    "industry",
]
SNAPSHOT_VERSION = "snapshot-rewrite-v1"
BARS_VERSION = "bars-320-v1"


def retry_request(request, attempts=3):
    for attempt in range(attempts):
        try:
            return request()
        except Exception:
            if attempt == attempts - 1:
                raise
            time.sleep(0.5 * (attempt + 1))


def collect_pages(fetch, page_size=500):
    pieces, start, expected = [], 0, None
    while expected is None or start < expected:
        total, page = fetch(start, start + page_size)
        if expected is None:
            expected = total
        if total != expected:
            raise DataProblem("分页过程中股票池数量改变，请重试")
        if page.empty:
            if start < expected:
                raise DataProblem("全市场分页提前结束")
            break
        if len(page) > page_size:
            raise DataProblem("全市场分页返回数量异常")
        pieces.append(page)
        start += len(page)
    if not pieces:
        raise DataProblem("全市场基础股票池为空")
    data = pd.concat(pieces, ignore_index=True)
    if len(data) != expected or data.ticker.duplicated().any():
        raise DataProblem("全市场分页有重复或缺失记录")
    return data


def allowed_security(row):
    specs = row.get("typespecs")
    if not isinstance(specs, (list, tuple, set)):
        return False
    specs = set(specs)
    return not specs.intersection({"preferred", "warrant", "unit"}) and (
        row["type"] == "dr" or (row["type"] == "stock" and "common" in specs)
    )


def frame_dump(frame):
    return frame.to_json(orient="table", date_format="iso", double_precision=15)


def frame_load(text):
    return pd.read_json(StringIO(text), orient="table")


class TradingViewProvider:
    def __init__(self, cache):
        self.cache = cache

    def fetch_page(self, start, end):
        # 3.2.2的limit参数是range终点，不是每页长度，第二页必须传1000而非500。
        return (
            Query("america")
            .select(*TV_FIELDS)
            .where(
                col("exchange").isin(["NASDAQ", "NYSE", "AMEX"]),
                col("currency") == "USD",
                col("type").isin(["stock", "dr"]),
            )
            .order_by("name")
            .offset(start)
            .limit(end)
            .get_scanner_data(timeout=25)
        )

    def fetch(self, window, progress, force=False):
        key = f"{SNAPSHOT_VERSION}:{window.as_of}"
        with self.cache.lock("source:tradingview"):
            cached = self.cache.get(key)
            if cached and (not force or not window.can_refresh):
                return frame_load(cached), {"snapshot_cached": True, "snapshot_calls": 0}
            if not window.can_refresh:
                raise DataProblem(
                    f"没有{window.as_of}的全市场快照。请在美股收盘30分钟后扫描一次；"
                    "盘中无法用实时接口还原昨日排名。"
                )
            page_calls = 0

            def page(start, end):
                nonlocal page_calls
                progress(0.05, f"读取全市场快照：已取得{start}条")

                def request():
                    nonlocal page_calls
                    page_calls += 1
                    return self.fetch_page(start, end)

                return retry_request(request)

            data = collect_pages(page)
            required = {"ticker", *TV_FIELDS}
            if not required.issubset(data.columns):
                raise DataProblem("TradingView响应缺少必需字段")
            data = data.loc[data.apply(allowed_security, axis=1)].copy()
            data["snapshot_date"] = (
                pd.to_datetime(data.time, unit="s", utc=True, errors="coerce")
                .dt.tz_convert(NEW_YORK)
                .dt.strftime("%Y-%m-%d")
            )
            data["listing_date"] = (
                pd.to_datetime(data.first_bar_time, unit="s", utc=True, errors="coerce")
                .dt.tz_convert(NEW_YORK)
                .dt.strftime("%Y-%m-%d")
            )
            data = data.rename(
                columns={
                    "market_cap_basic": "market_cap",
                    "Perf.1M": "return_1M",
                    "Perf.3M": "return_3M",
                    "Perf.6M": "return_6M",
                }
            )
            # 日期逐股核验；若整个快照日期都不对，禁止污染目标日期的缓存。
            if not data.snapshot_date.eq(window.as_of.isoformat()).any():
                raise DataProblem("TradingView快照尚未更新到目标交易日")
            self.cache.put(key, frame_dump(data))
            return data, {"snapshot_cached": False, "snapshot_calls": page_calls}


def yahoo_symbol(ticker):
    return ticker.split(":", 1)[-1].replace(".", "-")


class YahooSectorProvider:
    """按所选板块完整分页取成员，再与TradingView基础股票池交集；不使用Yahoo涨幅。"""

    def __init__(self, cache):
        self.cache = cache
        yf.set_tz_cache_location(str(cache.directory / "yfinance"))

    def fetch_page(self, sector, start, size):
        query = yf.EquityQuery(
            "and",
            [
                yf.EquityQuery("eq", ["sector", SECTORS[sector][1]]),
                yf.EquityQuery("is-in", ["exchange", "NMS", "NGM", "NCM", "NYQ", "ASE"]),
            ],
        )
        return yf.screen(query, offset=start, size=size, sortField="ticker", sortAsc=True)

    def fetch(self, snapshot, sector, as_of, progress, force=False):
        key = f"sector-members-v1:{as_of}:{sector}"
        calls = 0
        with self.cache.lock("source:yahoo"):
            payload = None if force else self.cache.get(key)
            cached = payload is not None
            if payload is None:
                symbols, expected, start = [], None, 0
                while expected is None or start < expected:
                    progress(0.15, f"读取{SECTORS[sector][0]}板块分类：已取得{start}只")

                    def request():
                        nonlocal calls
                        calls += 1
                        response = self.fetch_page(sector, start, 250)
                        if not isinstance(response, dict) or not isinstance(response.get("quotes"), list):
                            raise DataProblem("Yahoo板块分类响应无效")
                        return response

                    page = retry_request(request)
                    total = page.get("total")
                    if type(total) is not int or total < 1:
                        raise DataProblem("Yahoo板块分类数量无效或为空")
                    if expected is None:
                        expected = total
                    if total != expected or page.get("start") != start:
                        raise DataProblem("Yahoo板块分类分页数量或起点改变，请重试")
                    quotes = page["quotes"]
                    if not quotes or len(quotes) > 250:
                        raise DataProblem("Yahoo板块分类分页提前结束或数量异常")
                    for quote in quotes:
                        symbol = quote.get("symbol") if isinstance(quote, dict) else None
                        if not isinstance(symbol, str) or not symbol:
                            raise DataProblem("Yahoo板块分类缺少股票代码")
                        symbols.append(symbol)
                    start += len(quotes)
                if len(symbols) != expected or len(set(symbols)) != expected:
                    raise DataProblem("Yahoo板块分类存在重复或缺失，不能生成可靠排名")
                payload = {"symbols": symbols, "fetched_at": datetime.now(timezone.utc).isoformat()}
                # 仅完整成员列表写缓存；请求失败不得退回TradingView行业粗略映射。
                self.cache.put(key, payload)
        data = snapshot.copy()
        members = data.ticker.map(yahoo_symbol).isin(payload["symbols"])
        data["sector_key"] = None
        data.loc[members, "sector_key"] = sector
        if not members.any():
            raise DataProblem("Yahoo板块成员与基础股票池没有交集，请刷新分类后重试")
        return data, {
            "sector_source": "Yahoo Finance原生11板块分类（当前成员，非历史GICS成分）",
            "sector_members_cached": cached,
            "sector_calls": calls,
            "sector_fetched_at": payload["fetched_at"],
            "sector_source_count": len(payload["symbols"]),
            "sector_universe_count": int(members.sum()),
        }


def extract_symbol(frame, symbol):
    if frame is None or frame.empty:
        raise DataProblem("Yahoo日线下载为空")
    if isinstance(frame.columns, pd.MultiIndex):
        for level in range(frame.columns.nlevels):
            if symbol in frame.columns.get_level_values(level):
                extracted = frame.xs(symbol, axis=1, level=level).dropna(how="all")
                if extracted.empty:
                    raise DataProblem(f"Yahoo批量响应中{symbol}没有有效日线")
                return extracted
        raise DataProblem(f"Yahoo批量响应未包含{symbol}")
    extracted = frame.dropna(how="all")
    if extracted.empty:
        raise DataProblem("Yahoo日线没有有效记录")
    return extracted


class YahooHistoryProvider:
    def __init__(self, cache):
        self.cache = cache
        # 将yfinance内部数据库也置于项目缓存，避免写用户全局配置目录。
        yf.set_tz_cache_location(str(cache.directory / "yfinance"))

    def download(self, symbols, start, end, interval="1d"):
        return yf.download(
            symbols,
            start=start.isoformat(),
            end=end.isoformat(),
            interval=interval,
            auto_adjust=False,
            actions=False,
            repair=False,
            threads=4,
            progress=False,
            timeout=20,
            group_by="ticker",
            keepna=True,
        )

    def repair_recent_gaps(self, raw, symbol, as_of):
        index = pd.DatetimeIndex(raw.index)
        if index.tz is not None:
            index = index.tz_convert(NEW_YORK).tz_localize(None)
        raw = raw.copy()
        raw.index = index.normalize()
        valid = raw.dropna(subset=["High", "Low", "Close", "Volume"])
        dates = set(valid.index.date)
        missing = [day for day in sessions(as_of, 20) if day not in dates]
        if not missing or len(missing) > 3 or valid.empty or min(missing) < valid.index[0].date():
            return raw, []
        # 只用同源完整30分钟常规时段K线恢复，提前收盘按真实日历检查根数。
        intraday = retry_request(
            lambda: self.download(symbol, min(missing), as_of + timedelta(days=1), "30m")
        )
        intraday = extract_symbol(intraday, symbol)
        index = pd.DatetimeIndex(intraday.index)
        intraday.index = index.tz_localize(NEW_YORK) if index.tz is None else index.tz_convert(NEW_YORK)
        restored = []
        for day in missing:
            table = schedule(day, day)
            if table.empty:
                continue
            opened, closed = table.iloc[0][["market_open", "market_close"]]
            expected = pd.date_range(opened, closed, freq="30min", inclusive="left").tz_convert(NEW_YORK)
            part = intraday.loc[(intraday.index >= opened) & (intraday.index < closed)]
            if not part.index.equals(expected) or part[["High", "Low", "Close", "Volume"]].isna().any().any():
                continue
            key = pd.Timestamp(day)
            raw.loc[key, ["High", "Low", "Close", "Volume"]] = [
                part.High.max(),
                part.Low.min(),
                part.Close.iloc[-1],
                part.Volume.sum(),
            ]
            restored.append(day.isoformat())
        return raw.sort_index(), restored

    def fetch(self, candidates, as_of: date, progress, force=False):
        histories, issues = {}, []
        stats = {"cached": 0, "downloaded": 0, "repaired": 0, "calls": 0}
        tickers = candidates.ticker.tolist()
        if not tickers:
            return histories, issues, stats
        start, end = sessions(as_of, HISTORY_SESSIONS)[0], as_of + timedelta(days=1)
        # 一次来源锁内批量下载，避免yfinance全局会话及并发页面重复请求。
        with self.cache.lock("source:yahoo"):
            pending = []
            for ticker in tickers:
                key = f"{BARS_VERSION}:{as_of}:{ticker}"
                raw = None if force else self.cache.get(key)
                cooldown = None if force else self.cache.get(f"failed:{as_of}:{ticker}", max_age=300)
                if raw:
                    try:
                        histories[ticker] = normalize_bars(frame_load(raw), as_of)
                        stats["cached"] += 1
                        continue
                    except DataProblem:
                        pass  # 失效原始缓存只影响该股，其他成功缓存仍然复用。
                if cooldown:
                    issues.append({"ticker": ticker, "reason": cooldown, "fatal": True})
                else:
                    pending.append(ticker)
            for offset in range(0, len(pending), 25):
                batch = pending[offset : offset + 25]
                symbols = list(dict.fromkeys(yahoo_symbol(t) for t in batch))
                progress(
                    0.2 + 0.65 * offset / max(1, len(pending)),
                    f"核验完整日线：{len(histories)}/{len(tickers)}只（缓存{stats['cached']}只）",
                )
                try:

                    def download_batch():
                        stats["calls"] += 1
                        response = self.download(symbols, start, end)
                        if response is None or response.empty:
                            raise DataProblem("Yahoo批量下载为空")
                        return response

                    downloaded = retry_request(download_batch)
                except Exception as error:
                    downloaded = None
                    batch_error = str(error)
                for ticker in batch:
                    symbol = yahoo_symbol(ticker)
                    try:
                        if downloaded is None:
                            raise DataProblem(f"Yahoo下载失败：{batch_error}")
                        try:
                            raw = extract_symbol(downloaded, symbol)
                        except DataProblem:
                            # yf.download可能吞掉HTTP异常并返回空表；只补请求失败的股票。
                            def retry_one():
                                stats["calls"] += 1
                                return extract_symbol(self.download(symbol, start, end), symbol)

                            raw = retry_request(retry_one, attempts=2)
                        raw, restored = self.repair_recent_gaps(raw, symbol, as_of)
                        bars = normalize_bars(raw, as_of)
                        encoded = frame_dump(bars)
                        self.cache.put(f"{BARS_VERSION}:{as_of}:{ticker}", encoded)
                        # 首次计算也使用缓存规范化后的数值，保证首次与复用时口径一致。
                        histories[ticker] = frame_load(encoded)
                        stats["downloaded"] += 1
                        stats["repaired"] += bool(restored)
                    except Exception as error:
                        expected = isinstance(error, DataProblem) and error.expected
                        reason = str(error)
                        issues.append({"ticker": ticker, "reason": reason, "fatal": not expected})
                        if not expected:
                            self.cache.put(f"failed:{as_of}:{ticker}", reason)
        return histories, issues, stats
