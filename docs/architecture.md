# 项目架构

```text
frontend/
  src/app/                    React Router、页面框架、主题开关和全局样式
  src/features/industries/     行业与个股榜页面、周期切换、数据加载与类型
  src/features/market-scan/    全市场筛选栏、后台扫描状态、结果表和 CSV
  src/shared/                 通用 HTTP 请求
backend/
  api/main.py                 FastAPI 应用、静态资源和深层链接入口
  api/routers/industries.py    行业榜 API、Top 20 与 Top 50 边界
  api/routers/market.py        全市场扫描 API、运行状态和保存的结果
  api/schemas/industries.py    请求周期枚举与响应模型
  application/                行情读取和扫描流程
  domain/                     市值门槛、等权涨幅、排名及其他扫描规则
  data/                       TradingView 和 Yahoo 数据源、SQLite 缓存
tests/                        API、领域规则与数据层验证
```

## 行业榜数据流

React Router 的加载器向 `/api/industries` 或 `/api/industries/{industry}` 请求所选周期。FastAPI 从 TradingView 读取或复用最近完整交易日的快照。领域层先筛出市值达到 50 亿美元的股票，再计算行业均值与名次。行业详情对同一股票池做行业筛选和个股排名后，API 返回所选周期的前 50 只。

周期保存在 URL 的 `period` 参数中，取值为 `1d`、`1w`、`1m`、`3m` 或 `6m`，默认 `1d`。FastAPI 为行业总榜和详情 URL 提供 Vite 构建产物，React Router 再交给对应页面，因此直接输入地址和刷新都可用。

SQLite 默认在 `.cache/stock_scanner`，可用 `STOCK_SCANNER_CACHE_DIR` 覆盖。

## 全市场扫描数据流

React 向 `POST /api/market-scan` 提交筛选条件，并轮询 `GET /api/market-scan/status`。本地单进程 FastAPI 同时接收一个全市场任务。后台扫描复用 Python 应用和领域层，持久化结果后更新任务状态，前端通过 `GET /api/market-scan/result` 读取结果。分组、排序和导出在浏览器中处理。主题由顶部 Headless UI 开关修改并保存在浏览器。
