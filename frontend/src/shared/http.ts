/**
 * Thin `fetch` wrappers for calling the FastAPI JSON endpoints.
 * Automatically sends `Accept: application/json` and converts non-2xx FastAPI error
 * payloads (`{ detail }`) into thrown `Response` objects compatible with React Router
 * error boundaries and hook error handlers.
 */

/** Perform a JSON HTTP request and throw a `Response` carrying FastAPI's `detail` on failure. */
export async function requestJson<T>(url: string, init: RequestInit = {}): Promise<T> {
  const headers = new Headers(init.headers);
  headers.set("Accept", "application/json");
  const response = await fetch(url, { ...init, headers });
  if (response.ok) {
    return response.json() as Promise<T>;
  }
  const data: { detail?: unknown } = await response.json().catch(() => ({}));
  throw new Response(typeof data.detail === "string" ? data.detail : "暂时无法加载行情，请重试。", {
    status: response.status,
  });
}

/** Convenience wrapper for abortable `GET` requests returning JSON. */
export function getJson<T>(url: string, signal?: AbortSignal): Promise<T> {
  return requestJson(url, { signal });
}
