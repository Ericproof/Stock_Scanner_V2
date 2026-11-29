/**
 * React Router data loaders and URL helpers for the industry leaderboard feature.
 * Reads the active `period` query parameter from the URL, encodes industry names safely
 * (including names with `/`), and fetches `/api/industries` or `/api/industries/{industry}`.
 */

import type { LoaderFunctionArgs } from "react-router";

import { getJson } from "../../shared/http";
import { periods } from "./types";
import type { IndustryRanking, Period, StockRanking } from "./types";

/** Parse and validate the `period` query string parameter, defaulting to `"1d"`. */
function getPeriod(request: Request): Period {
  const period = new URL(request.url).searchParams.get("period");
  return periods.find(({ id }) => id === period)?.id ?? "1d";
}

/** Build a leaderboard URL that preserves the selected period for deep linking. */
export function rankingUrl(path: string, period: Period) {
  // Keep the selected period in shared links. A plain URL defaults to one day.
  return period === "1d" ? path : `${path}?period=${period}`;
}

/** Build the encoded route path for an industry detail page. */
export function industryPath(industry: string) {
  // Encode spaces and slashes so the industry name takes one URL segment.
  return `/industries/${encodeURIComponent(industry)}`;
}

/** Route loader for `/industries`: fetches top 20 industries for the requested period. */
export function loadIndustries({ request }: LoaderFunctionArgs) {
  return getJson<IndustryRanking>(
    rankingUrl("/api/industries", getPeriod(request)),
    request.signal,
  );
}

/** Route loader for `/industries/:industry`: fetches top 50 stocks in that industry. */
export function loadStocks({ request, params }: LoaderFunctionArgs) {
  if (!params.industry) {
    throw new Response("未找到该行业。", { status: 404 });
  }
  const path = `/api${industryPath(params.industry)}`;
  // Cancel this request if the user navigates away.
  return getJson<StockRanking>(rankingUrl(path, getPeriod(request)), request.signal);
}
