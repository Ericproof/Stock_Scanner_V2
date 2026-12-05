/**
 * Top-level client-side router, shared navigation shell, loading fallback, and route error boundary.
 * Connects `/industries`, `/industries/:industry`, and `/market-scan` to their pages and data loaders,
 * and redirects `/` and legacy `/sectors` URLs to `/industries`.
 */

import {
  createBrowserRouter,
  isRouteErrorResponse,
  Link,
  NavLink,
  Navigate,
  Outlet,
  ScrollRestoration,
  useRouteError,
} from "react-router";

import { IndustryDetailPage } from "../features/industries/IndustryDetailPage";
import { IndustryListPage } from "../features/industries/IndustryListPage";
import { loadIndustries, loadStocks } from "../features/industries/loaders";
import { MarketScanPage } from "../features/market-scan/MarketScanPage";
import { BrandMark } from "./BrandMark";
import { ThemeSwitch } from "./ThemeSwitch";

/** Shared site header, navigation links, theme toggle, and routed page outlet. */
function AppLayout() {
  return (
    <>
      <header className="site-header">
        <div className="site-header-content">
          <Link className="brand" to="/industries">
            <BrandMark />
            <span>Trend Scanner</span>
          </Link>
          <nav className="site-nav" aria-label="主导航">
            <NavLink className="header-link" to="/industries">行业榜</NavLink>
            <NavLink className="header-link" to="/market-scan">全市场趋势</NavLink>
          </nav>
          <ThemeSwitch />
        </div>
      </header>
      <main className="content"><Outlet /></main>
      <ScrollRestoration />
    </>
  );
}

/** Initial hydration fallback shown while the first route loader resolves. */
function LoadingPage() {
  return <p className="status-panel" role="status">正在读取行情快照…</p>;
}

/** Route-level error boundary rendering 404 or 503 snapshot unavailability panels. */
function RouteError() {
  const error = useRouteError();
  const missing = isRouteErrorResponse(error) && error.status === 404;
  const message = isRouteErrorResponse(error) && typeof error.data === "string"
    ? error.data
    : "暂时无法加载行情，请重试。";
  return (
    <section className="status-panel" role="alert">
      <h1>{missing ? "未找到该行业" : "行情暂不可用"}</h1>
      <p>{message}</p>
      {missing ? (
        <Link to="/industries">返回行业榜</Link>
      ) : (
        <button type="button" className="btn btn-secondary" onClick={() => window.location.reload()}>
          重新加载
        </button>
      )}
    </section>
  );
}

export const router = createBrowserRouter([
  {
    Component: AppLayout,
    HydrateFallback: LoadingPage,
    children: [
      { index: true, element: <Navigate to="/industries" replace /> },
      { path: "sectors", element: <Navigate to="/industries" replace /> },
      { path: "market-scan", Component: MarketScanPage },
      {
        path: "industries",
        ErrorBoundary: RouteError,
        children: [
          { index: true, loader: loadIndustries, Component: IndustryListPage },
          { path: ":industry", loader: loadStocks, Component: IndustryDetailPage },
        ],
      },
      { path: "*", element: <Navigate to="/industries" replace /> },
    ],
  },
]);
