# US Stock Scanner

[中文说明](#中文说明) · [Architecture Diagram / 架构图](#architecture-diagram)

A React, TypeScript, Vite, and React Router frontend served by a Python FastAPI backend. The interface uses Tailwind CSS and Headless UI for its controls, including a dark mode switch in the top-right navigation bar that saves your browser preference.

- **Industry leaderboard (`/industries`)**: Shows the top 20 industries for the selected period. Open an industry to see its top 50 qualifying stocks, and click a ticker to open its TradingView chart.
- **Full-market trend scanner (`/market-scan`)**: Runs a background scan to surface confirmed uptrend and early near-start candidates, displays one combined market signal (the weaker of SPY and QQQ), and supports CSV export. Switch between 1 day, 1 week, 1 month, 3 months, 6 months, and 1 year; the table displays just the selected period’s return and rank, with 1 month selected by default.

## Run locally

**Requirements** — Python 3.12 or newer, Node.js 20 or newer, and npm. Run the following commands from the repository root.

### 1. Install dependencies

```bash
python3 -m venv .venv
.venv/bin/python -m pip install --find-links ./vendor -r requirements.lock
npm --prefix frontend ci
```

### 2. Build and start the app

```bash
npm --prefix frontend run build
.venv/bin/python -m uvicorn app:app --host 127.0.0.1 --port 8501
```

Open [the industry leaderboard](http://127.0.0.1:8501/industries), [the full-market scanner](http://127.0.0.1:8501/market-scan), or [the API documentation](http://127.0.0.1:8501/docs). If port 8501 is already in use, choose another port with `--port` and use it in the browser URL.

### Frontend development with hot reload

Keep FastAPI running on port 8501. In a second terminal, run `npm --prefix frontend run dev` and open the local URL printed by Vite. Vite forwards `/api` requests to FastAPI.

### Run with Docker Compose (recommended)

Build and start the two-container stack (**Nginx frontend** + **FastAPI backend**) on `127.0.0.1:8501` with a persistent SQLite cache (`scanner_cache` volume):

```bash
docker compose up -d --build
```

On macOS, you can double-click `启动选股器.command` for one-click startup (auto-starts Docker Desktop if needed, builds/starts both containers, waits for health checks, and opens the browser) and double-click `停止选股器.command` (or run `docker compose down`) to stop the containers while preserving the `scanner_cache` volume.

To customize host port or cache retention, copy `.env.example` to `.env` or override inline (for example, `PORT=8502 docker compose up -d --build`).

### Run the checks

```bash
.venv/bin/python -m pip install -e '.[dev]'
.venv/bin/python -m pytest -q
.venv/bin/ruff check backend tests app.py
npm --prefix frontend run build
```

## Data rules and architecture

- Both the **industry leaderboard** and **industry stock detail** pages let you switch between **1 day, 1 week, 1 month, 3 months, and 6 months** and display only the selected period’s return, rank, and comparison against SPY (outperform / underperform / flat); the stock detail page also shows each stock’s market-wide 1–99 Relative Strength (RS) score for the selected period. The URL stores the selected period (`?period=`) so it stays selected when you open a detail page or share the link.
- For the industry leaderboard, the backend groups stocks by TradingView’s `industry` field and excludes stocks below **USD 5 billion** in market capitalization or with missing market cap before calculating ranks and equal-weight industry returns (using constituents with data for that period). Ties share the best rank.
- The app operates on the latest complete US (NYSE) trading session snapshot. On a fresh install, if you open the app during trading hours and no prior snapshot exists, reload the page at least **30 minutes after the US market closes**. In the industry leaderboard, 1-day returns come from TradingView’s daily `change` field, while longer periods use TradingView Screener Performance (`Perf.W`–`Perf.6M`).
- For the full-market trend scanner, a single-flight background worker downloads and verifies up to 1,008 daily OHLCV sessions from Yahoo Finance (cross-checked against TradingView closes, repairing 1–3 day gaps only from complete 30-minute regular-session bars), evaluates EMA50/EMA200 trend rules, 52-week range, SPY relative strength, 6-period returns and ranks (`1d`–`1y`), and the SPY/QQQ traffic-light signal.
- FastAPI serves the built frontend (`frontend/dist`) together with the industry and market-scan APIs on the same port. The data layer stores daily snapshots, verified daily bars, and persisted scan results in SQLite under `.cache/stock_scanner` by default, and automatically runs cleanup every 5 days (`STOCK_SCANNER_CACHE_CLEANUP_DAYS`, set to `0` to disable) to keep only the most recent 5 days of cache data (`STOCK_SCANNER_CACHE_RETENTION_DAYS`, while preserving persisted scan results and the latest active session) and compact the database. Set `STOCK_SCANNER_CACHE_DIR` to use another directory. See the [architecture diagram](#architecture-diagram) and [project architecture notes](docs/architecture.md).

## 中文说明

前端使用 React、TypeScript、Vite 和 React Router，后端使用 Python FastAPI。界面使用 Tailwind CSS 和 Headless UI 构建控件，导航右上角的夜间模式开关会保存浏览器偏好。

- **行业涨幅榜（`/industries`）**：按所选周期显示涨幅前 20 个行业。点行业可查看前 50 只达标个股，点股票代码可打开 TradingView 图表。
- **全市场趋势页（`/market-scan`）**：通过后台扫描显示「上升趋势」「接近启动」两类候选股和单个大盘综合灯（取 SPY 和 QQQ 中较弱的一档），支持导出 CSV。可切换 1 天、1 周、1 个月、3 个月、6 个月或 1 年，表格只显示所选周期的涨幅和排名，默认选中 1 个月。

### 本地运行

**环境要求** — 需要 Python 3.12 或以上版本、Node.js 20 或以上版本，以及 npm。在项目根目录执行以下命令。

### 1. 安装依赖

```bash
python3 -m venv .venv
.venv/bin/python -m pip install --find-links ./vendor -r requirements.lock
npm --prefix frontend ci
```

### 2. 构建并启动

```bash
npm --prefix frontend run build
.venv/bin/python -m uvicorn app:app --host 127.0.0.1 --port 8501
```

打开[行业涨幅榜](http://127.0.0.1:8501/industries)、[全市场趋势](http://127.0.0.1:8501/market-scan)或 [API 文档](http://127.0.0.1:8501/docs)。如果 8501 端口已被占用，可用 `--port` 换一个端口，并用对应的浏览器地址打开。

### 前端开发和热更新

让 FastAPI 在 8501 端口运行，另开终端执行 `npm --prefix frontend run dev`，打开 Vite 打印的本地地址。Vite 会把 `/api` 请求转发给 FastAPI。

### 使用 Docker Compose 一键运行（推荐）

构建并在 `127.0.0.1:8501` 启动双容器应用（**Nginx 前端容器** + **FastAPI 后端容器**），SQLite 缓存持久化在 `scanner_cache` 命名卷中：

```bash
docker compose up -d --build
```

macOS 下可直接双击 `启动选股器.command` 一键启动（自动拉起 Docker Desktop、构建并启动前后端容器、等待健康检查通过后自动打开浏览器）；双击 `停止选股器.command`（或运行 `docker compose down`）即可停止服务，同时保留 `scanner_cache` 历史缓存卷。

如需修改宿主机端口或缓存清理周期，可复制 `.env.example` 为 `.env` 调整配置，或临时传入环境变量（例如 `PORT=8502 docker compose up -d --build`）。

### 运行检查

```bash
.venv/bin/python -m pip install -e '.[dev]'
.venv/bin/python -m pytest -q
.venv/bin/ruff check backend tests app.py
npm --prefix frontend run build
```

### 数据口径和架构

- **行业涨幅榜**和**行业个股详情页**支持在 **1 天、1 周、1 个月、3 个月、6 个月**间切换，表格仅显示当前所选周期的涨幅、排名以及相对大盘（SPY）的对比结果（强于大盘 / 弱于大盘 / 持平），个股详情页同时显示当前周期的全市场 1–99 RS 相对强度评分。所选周期保存在 URL（`?period=`）中，打开详情和分享链接时会带上该周期。
- 行业榜按 TradingView 的 `industry` 字段分组。在计算排名和行业等权涨幅前，会排除市值低于 **50 亿美元**或缺少市值的股票；行业涨幅按有同期数据的成分股等权计算，同涨幅并列。
- 应用使用最近一个完整美股（NYSE）交易日的快照。首次在盘中打开时，如果尚无上一交易日的缓存，请在美股收盘至少 **30 分钟后**重新加载。行业榜的 1 天涨幅采用 TradingView 的 `change` 字段，其余周期采用 TradingView Screener Performance（`Perf.W`–`Perf.6M`）。
- 全市场趋势扫描由单任务后台线程执行，从 Yahoo Finance 拉取并核验最多 1,008 个交易日的完整日线（与 TradingView 收盘价交叉核验，仅用完整 30 分钟常规时段 K 线修补 1–3 天缺口），计算 EMA50/EMA200 趋势规则、52 周高低点位置、相对 SPY 强弱、6 周期涨幅排名（`1d`–`1y`）以及 SPY/QQQ 大盘综合灯信号。
- FastAPI 在同一端口提供构建好的前端（`frontend/dist`）以及行业榜和全市场扫描接口。数据层默认将日快照、核验日线和扫描结果写入 `.cache/stock_scanner` 下的 SQLite 缓存，可通过 `STOCK_SCANNER_CACHE_DIR` 更改；并默认每 5 天自动清理一次缓存（`STOCK_SCANNER_CACHE_CLEANUP_DAYS`，设为 `0` 关闭），只保留最近 5 天的数据（`STOCK_SCANNER_CACHE_RETENTION_DAYS`，同时保留已保存的扫描结果与当前最新交易日缓存）并执行压缩回收空间。更多说明见下方[架构图](#architecture-diagram)及[项目架构](docs/architecture.md)。

## Architecture Diagram

```mermaid
flowchart TB
    Browser["Browser / 浏览器"]

    subgraph Frontend["Frontend / React + TypeScript + Vite"]
        Router["React Router & ThemeSwitch / 路由与主题切换"]
        IndUI["Industry Pages / 行业榜与个股详情<br/>/industries & /industries/:industry"]
        ScanUI["Market Scan Page / 全市场趋势页<br/>/market-scan (Tabs, 6-period sort, CSV)"]
    end

    subgraph API["API Layer / FastAPI + Uvicorn (backend/api)"]
        Static["SPA Entry & Static Assets / 前端静态资源<br/>index.html & /assets"]
        IndAPI["Industries Router<br/>GET /api/industries & /api/industries/{industry}"]
        ScanAPI["Market Scan Router<br/>POST /api/market-scan · GET /status & /result"]
    end

    subgraph App["Application Layer / 应用编排 (backend/application)"]
        IndSvc["industry_rankings.py<br/>Load latest session rankings / 读取行业榜"]
        JobMgr["scan_jobs.py (MarketScanJobs)<br/>Single-flight background thread / 单任务后台线程"]
        Scanner["scanner.py<br/>Orchestrate scan & persistence / 编排扫描与落盘"]
    end

    subgraph Domain["Domain Layer / 纯规则计算 (backend/domain)"]
        Cal["calendar.py<br/>NYSE calendar & 30m post-close buffer / 交易日历"]
        IndRule["industry.py<br/>USD 5B floor, equal-weight returns & ranks / 行业规则"]
        TrendRule["uptrend.py & metrics.py<br/>1008-bar checks, EMA50/200, RS & 6-period ranks"]
        LightRule["market_lights.py<br/>SPY & QQQ traffic-light signal / 大盘综合灯"]
    end

    subgraph Data["Data Layer & External Sources / 数据层与外部数据源 (backend/data)"]
        TVProv["TradingViewProvider / 全市场快照源"]
        YFProv["YahooHistoryProvider & YahooSectorProvider<br/>Daily OHLCV, 30m gap repair & sectors"]
        Cache[("SQLite Cache (WAL + file locks)<br/>.cache/stock_scanner/cache.sqlite3")]
        TVExt(("TradingView Screener"))
        YFExt(("Yahoo Finance"))
    end

    Browser -->|"Open / refresh / 打开或刷新"| Static
    Static --> Router
    Router --> IndUI
    Router --> ScanUI

    IndUI -->|"GET JSON (?period=)"| IndAPI
    ScanUI <-->|"Start, poll progress, read result"| ScanAPI

    IndAPI --> IndSvc
    ScanAPI --> JobMgr
    ScanAPI -->|"Read saved result"| Cache
    JobMgr --> Scanner

    IndSvc --> Cal
    IndSvc --> TVProv
    IndSvc --> IndRule
    IndRule -->|"Top 20 industries / Top 50 stocks"| IndAPI

    Scanner --> Cal
    Scanner --> TVProv
    Scanner --> YFProv
    Scanner --> TrendRule
    Scanner --> LightRule
    Scanner -->|"Atomic save / 事务保存"| Cache

    TVProv <--> Cache
    YFProv <--> Cache
    TVProv -->|"When can_refresh / 可更新时"| TVExt
    YFProv -->|"Batch OHLCV & 30m repair"| YFExt
```
