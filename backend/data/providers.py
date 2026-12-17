"""External market data providers for TradingView snapshots and Yahoo Finance data.

Contains three cache-aware providers:
- `TradingViewProvider`: Paginates US common stocks & DRs (NASDAQ/NYSE/AMEX) with
  market cap, industry, and multi-period performance fields.
- `YahooSectorProvider`: Paginates Yahoo Finance's native 11 sector memberships and
  intersects them with the TradingView base universe.
- `YahooHistoryProvider`: Batch-downloads up to 1,008 daily OHLCV bars via `yfinance`,
  reconstructs rare 1-3 day gaps from complete 30-minute regular-session bars, and
  caches normalized bars and failure cooldowns in SQLite.
"""

import time
from datetime import date, datetime, timedelta, timezone
from io import StringIO
from math import isfinite

import pandas as pd
import yfinance as yf
from tradingview_screener import Query, col

from ..domain.calendar import NEW_YORK, schedule, sessions
from ..domain.industry import PERFORMANCE_FIELDS
from ..domain.market_lights import SPY_TICKER
from ..domain.metrics import normalize_bars
from ..domain.models import HISTORY_SESSIONS, DataProblem
from ..domain.sectors import SECTORS

# Columns fetched from the TradingView Screener API for each US equity.
TV_FIELDS = [
    "name",
    "exchange",
    "currency",
    "type",
    "typespecs",
    "close",
    "first_bar_time",
    "time",
    "sector",
    "industry",
    "market_cap_basic",
    *PERFORMANCE_FIELDS.values(),
]
SNAPSHOT_VERSION = "snapshot-rewrite-v1"
BENCHMARK_VERSION = "benchmark-v1"
BARS_VERSION = "bars-1008-ohlcv-v1"


def retry_request(request, attempts=3):
    """Retry a callable up to `attempts` times with linear backoff."""
    for attempt in range(attempts):
        try:
            return request()
        except Exception:
            if attempt == attempts - 1:
                raise
            time.sleep(0.5 * (attempt + 1))


def collect_pages(fetch, page_size=500):
    """Paginate a TradingView query while asserting stable totals and zero duplicates."""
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
    """Keep common stocks and depositary receipts while excluding preferreds, warrants, and units."""
    specs = row.get("typespecs")
    if not isinstance(specs, (list, tuple, set)):
        return False
    specs = set(specs)
    return not specs.intersection({"preferred", "warrant", "unit"}) and (
        row["type"] == "dr" or (row["type"] == "stock" and "common" in specs)
    )


def frame_dump(frame):
    """Serialize a DataFrame to pandas table-oriented JSON for SQLite storage."""
    return frame.to_json(orient="table", date_format="iso", double_precision=15)


def frame_load(text):
    """Deserialize a DataFrame previously written with `frame_dump`."""
    return pd.read_json(StringIO(text), orient="table")


class TradingViewProvider:
    """Fetches and caches end-of-day US stock universe snapshots from TradingView."""

    def __init__(self, cache):
        self.cache = cache

    def fetch_page(self, start, end):
        # In tradingview-screener 3.2.2, `limit` is the range end offset, not page size.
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

    def fetch(self, window, progress, force=False, *, require_performance=False):
        """Return the TradingView snapshot for `window.as_of`, reusing cache whenever valid.

        During US market hours (`not window.can_refresh`), if `window.as_of` has no cached
        snapshot yet, falls back to the most recent earlier cached EOD snapshot so pages
        and scans remain usable instead of failing until after market close.
        """
        key = f"{SNAPSHOT_VERSION}:{window.as_of}"
        with self.cache.lock("source:tradingview"):
            cached = self.cache.get(key)
            if cached and (not force or not window.can_refresh):
                snapshot = frame_load(cached)
                has_cap = {"market_cap_basic", "market_cap"} & set(snapshot.columns)
                has_performance = set(PERFORMANCE_FIELDS.values()).issubset(snapshot.columns)
                if require_performance and not window.can_refresh and not (has_cap and has_performance):
                    raise DataProblem("当前缓存缺少市值或涨幅字段，待美股收盘后可更新行业榜")
                if not window.can_refresh or (has_cap and (has_performance or not require_performance)):
                    return snapshot, {
                        "snapshot_cached": True,
                        "snapshot_calls": 0,
                        "snapshot_as_of": window.as_of.isoformat(),
                        "snapshot_stale": False,
                    }
            if not window.can_refresh:
                for fallback_date, fallback_key in self.cache.list_dated_keys(
                    SNAPSHOT_VERSION, before_or_on=window.as_of
                ):
                    if fallback_date == window.as_of:
                        continue
                    fallback_raw = self.cache.get(fallback_key)
                    if not fallback_raw:
                        continue
                    snapshot = frame_load(fallback_raw)
                    has_cap = {"market_cap_basic", "market_cap"} & set(snapshot.columns)
                    has_performance = set(PERFORMANCE_FIELDS.values()).issubset(snapshot.columns)
                    if require_performance and not (has_cap and has_performance):
                        continue
                    return snapshot, {
                        "snapshot_cached": True,
                        "snapshot_calls": 0,
                        "snapshot_as_of": fallback_date.isoformat(),
                        "snapshot_stale": True,
                    }
                raise DataProblem(
                    f"没有{window.as_of}的全市场快照。请在美股收盘30分钟后扫描一次；"
                    "盘中无法用实时接口还原昨日快照。"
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
            # Verify dates per stock; never pollute the target-day cache if no row matches `as_of`.
            if not data.snapshot_date.eq(window.as_of.isoformat()).any():
                raise DataProblem("TradingView快照尚未更新到目标交易日")
            self.cache.put(key, frame_dump(data))
            return data, {
                "snapshot_cached": False,
                "snapshot_calls": page_calls,
                "snapshot_as_of": window.as_of.isoformat(),
                "snapshot_stale": False,
            }

    def fetch_benchmark_row(self, ticker=SPY_TICKER):
        """Fetch a single benchmark ETF row (e.g. SPY) with multi-period performance fields."""
        query = (
            Query("america")
            .set_tickers(ticker)
            .select("name", "time", "close", *PERFORMANCE_FIELDS.values())
        )
        # Clear default equity-only filters so ETFs such as AMEX:SPY are returned.
        query.query.pop("filter", None)
        query.query.pop("filter2", None)
        return query.get_scanner_data(timeout=25)

    def fetch_benchmark(self, window, ticker=SPY_TICKER, force=False, *, as_of=None):
        """Return cached or freshly fetched TradingView multi-period returns for a benchmark ETF."""
        target_as_of = as_of or window.as_of
        key = f"{BENCHMARK_VERSION}:{target_as_of}:{ticker}"
        empty = {period: None for period in PERFORMANCE_FIELDS}
        with self.cache.lock("source:tradingview"):
            cached = self.cache.get(key)
            if cached is not None and (not force or not window.can_refresh or target_as_of != window.as_of):
                return {period: cached.get(period) for period in PERFORMANCE_FIELDS}
            if not window.can_refresh or target_as_of != window.as_of:
                return empty
            _, data = retry_request(lambda: self.fetch_benchmark_row(ticker))
            if data.empty:
                return empty
            row = data.iloc[0]
            stamp = pd.to_datetime(row.get("time"), unit="s", utc=True, errors="coerce")
            if pd.isna(stamp) or stamp.tz_convert(NEW_YORK).strftime("%Y-%m-%d") != target_as_of.isoformat():
                return empty
            returns = {}
            for period, field in PERFORMANCE_FIELDS.items():
                value = pd.to_numeric(row.get(field), errors="coerce")
                returns[period] = float(value) if pd.notna(value) and isfinite(float(value)) else None
            self.cache.put(key, returns)
            return returns


def yahoo_symbol(ticker):
    """Convert a TradingView `EXCHANGE:SYM.B` ticker into Yahoo Finance's `SYM-B` format."""
    return ticker.split(":", 1)[-1].replace(".", "-")


class YahooSectorProvider:
    """Paginate Yahoo Finance sector members and intersect them with the TradingView universe."""

    def __init__(self, cache):
        self.cache = cache
        yf.set_tz_cache_location(str(cache.directory / "yfinance"))

    def fetch_page(self, sector, start, size):
        """Fetch one page of US exchange equities belonging to a Yahoo Finance sector."""
        query = yf.EquityQuery(
            "and",
            [
                yf.EquityQuery("eq", ["sector", SECTORS[sector][1]]),
                yf.EquityQuery("is-in", ["exchange", "NMS", "NGM", "NCM", "NYQ", "ASE"]),
            ],
        )
        return yf.screen(query, offset=start, size=size, sortField="ticker", sortAsc=True)

    def fetch(self, snapshot, sector, as_of, progress, force=False):
        """Tag rows in a copy of `snapshot` that belong to `sector` using cached or freshly paged data."""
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
                    raise DataProblem("Yahoo板块分类存在重复或缺失")
                payload = {"symbols": symbols, "fetched_at": datetime.now(timezone.utc).isoformat()}
                # Only cache a verified complete membership list; never fall back to TradingView mapping.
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
    """Extract a single symbol's OHLCV DataFrame from a single- or multi-ticker yfinance download."""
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
    """Downloads, repairs, normalizes, and caches daily OHLCV histories from Yahoo Finance."""

    def __init__(self, cache):
        self.cache = cache
        # Keep yfinance's timezone cache inside the project cache directory.
        yf.set_tz_cache_location(str(cache.directory / "yfinance"))

    def download(self, symbols, start, end, interval="1d"):
        """Invoke `yfinance.download` with unadjusted raw bars and consistent options."""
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
        """Reconstruct 1-3 missing recent daily bars only when complete 30m regular-session bars exist."""
        index = pd.DatetimeIndex(raw.index)
        if index.tz is not None:
            index = index.tz_convert(NEW_YORK).tz_localize(None)
        raw = raw.copy()
        raw.index = index.normalize()
        fields = ["High", "Low", "Close", "Volume"]
        if "Open" in raw:
            fields.insert(0, "Open")
        if not set(fields).issubset(raw.columns):
            raise DataProblem("Yahoo日线缺少必要OHLCV字段")
        valid = raw.dropna(subset=fields)
        dates = set(valid.index.date)
        missing = [day for day in sessions(as_of, 20) if day not in dates]
        if not missing or len(missing) > 3 or valid.empty or min(missing) < valid.index[0].date():
            return raw, []
        # Rebuild missing days only from complete 30-minute regular-session bars matching NYSE hours.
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
            if (
                not set(fields).issubset(part.columns)
                or not part.index.equals(expected)
                or part[fields].isna().any().any()
            ):
                continue
            key = pd.Timestamp(day)
            raw.loc[key, ["High", "Low", "Close", "Volume"]] = [
                part.High.max(),
                part.Low.min(),
                part.Close.iloc[-1],
                part.Volume.sum(),
            ]
            if "Open" in fields:
                raw.loc[key, "Open"] = part.Open.iloc[0]
            restored.append(day.isoformat())
        return raw.sort_index(), restored

    def fetch(self, candidates, as_of: date, progress, force=False):
        """Fetch verified daily bar histories for all requested tickers in batches of 25."""
        histories, issues = {}, []
        stats = {"cached": 0, "downloaded": 0, "repaired": 0, "calls": 0}
        tickers = candidates.ticker.tolist()
        if not tickers:
            return histories, issues, stats
        start, end = sessions(as_of, HISTORY_SESSIONS)[0], as_of + timedelta(days=1)
        # Serialize Yahoo batch downloads under a source lock to prevent duplicate concurrent requests.
        with self.cache.lock("source:yahoo"):
            pending = []
            for ticker in tickers:
                key = f"{BARS_VERSION}:{as_of}:{ticker}"
                raw = None if force else self.cache.get(key)
                failure_key = f"failed:{key}"
                cooldown = None if force else self.cache.get(failure_key, max_age=300)
                if raw:
                    try:
                        histories[ticker] = normalize_bars(frame_load(raw), as_of, min_sessions=2)
                        stats["cached"] += 1
                        continue
                    except DataProblem:
                        pass  # A corrupted cache entry only invalidates this single ticker.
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
                            # `yf.download` can swallow HTTP errors for individual symbols; retry just that one.
                            def retry_one():
                                stats["calls"] += 1
                                return extract_symbol(self.download(symbol, start, end), symbol)

                            raw = retry_request(retry_one, attempts=2)
                        raw, restored = self.repair_recent_gaps(raw, symbol, as_of)
                        bars = normalize_bars(raw, as_of, min_sessions=2)
                        encoded = frame_dump(bars)
                        self.cache.put(f"{BARS_VERSION}:{as_of}:{ticker}", encoded)
                        # Reload the JSON-encoded frame so first-run and cached runs use identical precision.
                        histories[ticker] = frame_load(encoded)
                        stats["downloaded"] += 1
                        stats["repaired"] += bool(restored)
                    except Exception as error:
                        expected = isinstance(error, DataProblem) and error.expected
                        reason = str(error)
                        issues.append({"ticker": ticker, "reason": reason, "fatal": not expected})
                        if not expected:
                            failure_key = f"failed:{BARS_VERSION}:{as_of}:{ticker}"
                            self.cache.put(failure_key, reason)
        return histories, issues, stats
