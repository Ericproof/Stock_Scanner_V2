/**
 * Custom React hook managing the lifecycle of the whole-market trend scanner.
 * Restores any running job and previously saved scan result on mount, polls
 * `/api/market-scan/status` sequentially while a scan is active, fetches the persisted
 * result upon completion, and reconciles HTTP 409 conflicts when another tab starts a scan.
 */

import { useEffect, useState } from "react";

import { getJson, requestJson } from "../../shared/http";
import type { MarketScanResult, ScanFilters, ScanJob } from "./types";

const endpoint = "/api/market-scan";
const statusUrl = `${endpoint}/status`;
const resultUrl = `${endpoint}/result`;

/** Extract a human-readable error message from a thrown `Response` or network exception. */
async function describeError(error: unknown) {
  return error instanceof Response ? error.text() : "无法连接扫描服务，请稍后重试。";
}

/** State and controller hook driving `MarketScanPage`. */
export function useMarketScan() {
  const [result, setResult] = useState<MarketScanResult | null>(null);
  const [job, setJob] = useState<ScanJob | null>(null);
  const [loading, setLoading] = useState(true);
  const [starting, setStarting] = useState(false);
  const [error, setError] = useState("");

  // Restore any in-flight job status and the latest saved result when the page mounts.
  useEffect(() => {
    const controller = new AbortController();

    async function restore() {
      try {
        const currentJob = await getJson<ScanJob | null>(statusUrl, controller.signal);
        setJob(currentJob);
        setResult(await getJson<MarketScanResult | null>(resultUrl, controller.signal));
      } catch (error) {
        if (!controller.signal.aborted) setError(await describeError(error));
      } finally {
        if (!controller.signal.aborted) setLoading(false);
      }
    }
    void restore();
    return () => controller.abort();
  }, []);

  // Poll background job progress sequentially while `job.state === "running"`.
  const running = job?.state === "running";
  const jobId = job?.id;
  useEffect(() => {
    if (!running) return;
    const controller = new AbortController();
    let timer: number;

    async function poll() {
      try {
        const snapshot = await getJson<ScanJob | null>(statusUrl, controller.signal);
        if (snapshot?.state === "complete") {
          // The result is already in SQLite by the time the job completes.
          setResult(await getJson<MarketScanResult | null>(resultUrl, controller.signal));
        }
        if (controller.signal.aborted) return;
        setJob(snapshot);
        setError(snapshot ? "" : "扫描服务已重启，请重新开始扫描。");
        if (snapshot?.state !== "running") return;
      } catch (error) {
        if (controller.signal.aborted) return;
        const message = await describeError(error);
        if (controller.signal.aborted) return;
        setError(message);
      }
      timer = window.setTimeout(poll, 1500);
    }

    // Poll after each response so slow requests never overlap.
    timer = window.setTimeout(poll, 1000);
    return () => {
      controller.abort();
      window.clearTimeout(timer);
    };
  }, [running, jobId]);

  /** Submit filter parameters to start a new background whole-market scan. */
  async function start(filters: ScanFilters) {
    setError("");
    setStarting(true);
    try {
      setJob(await requestJson<ScanJob>(endpoint, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(filters),
      }));
    } catch (error) {
      if (error instanceof Response && error.status === 409) {
        // Another tab may have started the same whole-market job.
        try {
          const currentJob = await getJson<ScanJob | null>(statusUrl);
          if (currentJob) {
            setJob(currentJob);
            if (currentJob.state === "complete") {
              setResult(await getJson<MarketScanResult | null>(resultUrl));
            }
            return;
          }
        } catch (statusError) {
          setError(await describeError(statusError));
          return;
        }
      }
      setError(await describeError(error));
    } finally {
      setStarting(false);
    }
  }

  return { result, job, loading, busy: running || starting, error, start };
}
