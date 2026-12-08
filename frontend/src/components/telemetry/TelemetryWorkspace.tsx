"use client";

import { useMemo, useState } from "react";
import { motion } from "motion/react";
import { Activity, Clock, Info, Trash2 } from "lucide-react";
import { useStudioStore, type CapturedHttpTrace } from "@/stores/studio-store";
import { formatTimestampTime } from "@/lib/utils";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { CopyButton } from "@/components/ui/copy-button";

type StatusFilter = "all" | "2xx" | "failed";

function isTraceSuccessful(trace: CapturedHttpTrace): boolean {
  if (typeof trace.ok === "boolean") {
    return trace.ok;
  }
  return trace.status >= 200 && trace.status < 300;
}

export function TelemetryWorkspace() {
  const traces = useStudioStore((s) => s.traces);
  const clearTraces = useStudioStore((s) => s.clearTraces);

  const [methodFilter, setMethodFilter] = useState("ALL");
  const [statusFilter, setStatusFilter] = useState<StatusFilter>("all");
  const [endpointFilter, setEndpointFilter] = useState("");
  const [selectedId, setSelectedId] = useState<string | null>(null);

  const summary = useMemo(() => {
    const total = traces.length;
    let successCount = 0;
    let totalRtt = 0;
    const statusDist: Record<string, number> = {};

    for (const trace of traces) {
      if (isTraceSuccessful(trace)) {
        successCount += 1;
      }
      totalRtt += trace.durationMs;
      const key = trace.status ? String(trace.status) : "ERR";
      statusDist[key] = (statusDist[key] ?? 0) + 1;
    }

    return {
      total,
      successCount,
      failedCount: total - successCount,
      avgRttMs: total > 0 ? Math.round(totalRtt / total) : null,
      mostRecent: traces[0] ?? null,
      statusDist: Object.entries(statusDist).sort(([a], [b]) => a.localeCompare(b)),
    };
  }, [traces]);

  const filteredTraces = useMemo(() => {
    const query = endpointFilter.trim().toLowerCase();
    return traces.filter((trace) => {
      if (methodFilter !== "ALL" && trace.method.toUpperCase() !== methodFilter) {
        return false;
      }
      const ok = isTraceSuccessful(trace);
      if (statusFilter === "2xx" && !ok) {
        return false;
      }
      if (statusFilter === "failed" && ok) {
        return false;
      }
      if (query && !trace.path.toLowerCase().includes(query)) {
        return false;
      }
      return true;
    });
  }, [traces, methodFilter, statusFilter, endpointFilter]);

  const selectedTrace =
    filteredTraces.find((t) => t.id === selectedId) ?? filteredTraces[0] ?? null;

  return (
    <motion.div
      initial={{ opacity: 0, y: 4 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ duration: 0.16 }}
      className="space-y-5"
    >
      {/* Header + Mandatory Disclosure */}
      <section className="rounded-xl border border-slate-400/15 bg-[#0F131A]/90 p-4 sm:p-5 space-y-3">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div className="space-y-1">
            <div className="flex flex-wrap items-center gap-2">
              <Activity className="h-4 w-4 text-[#22C55E]" />
              <h1 className="text-base font-semibold text-[#F1F5F9] sm:text-lg">
                Client Runtime Telemetry
              </h1>
              <Badge variant="neutral" className="font-mono-tabular">
                In-Memory Browser Session ({traces.length} captured)
              </Badge>
            </div>
            <p className="text-xs text-[#94A3B8]">
              Inspect HTTP requests initiated by this frontend client, measured round-trip timings,
              correlation IDs, rate-limit headers, and non-sensitive error details.
            </p>
          </div>

          <Button
            type="button"
            variant="secondary"
            size="sm"
            disabled={traces.length === 0}
            onClick={() => {
              clearTraces();
              setSelectedId(null);
            }}
          >
            <Trash2 className="h-3.5 w-3.5" />
            Clear Local History
          </Button>
        </div>

        <div className="flex items-start gap-2 rounded-lg border border-[#38BDF8]/25 bg-[#38BDF8]/5 px-3 py-2.5 text-xs text-[#CBD5E1]">
          <Info className="mt-0.5 h-4 w-4 shrink-0 text-[#38BDF8]" />
          <p className="leading-relaxed">
            These metrics describe requests observed by this browser session. Server-side
            OpenTelemetry metrics and spans are not exposed through the current backend API.
          </p>
        </div>
      </section>

      {/* Client-Observed Summary Cards */}
      <section
        aria-label="Client-observed telemetry summary metrics"
        className="grid gap-3 sm:grid-cols-2 lg:grid-cols-5"
      >
        <div className="rounded-xl border border-slate-400/15 bg-[#0F131A]/90 px-4 py-3">
          <span className="text-[10px] uppercase tracking-wider text-[#64748B]">
            Client Total Requests
          </span>
          <p className="mt-1 font-mono-tabular text-lg font-semibold text-[#F1F5F9]">
            {summary.total}
          </p>
        </div>

        <div className="rounded-xl border border-slate-400/15 bg-[#0F131A]/90 px-4 py-3">
          <span className="text-[10px] uppercase tracking-wider text-[#64748B]">
            Client Successful
          </span>
          <p className="mt-1 font-mono-tabular text-lg font-semibold text-[#4ADE80]">
            {summary.successCount}
          </p>
        </div>

        <div className="rounded-xl border border-slate-400/15 bg-[#0F131A]/90 px-4 py-3">
          <span className="text-[10px] uppercase tracking-wider text-[#64748B]">
            Client Failed
          </span>
          <p className="mt-1 font-mono-tabular text-lg font-semibold text-[#F87171]">
            {summary.failedCount}
          </p>
        </div>

        <div className="rounded-xl border border-slate-400/15 bg-[#0F131A]/90 px-4 py-3">
          <span className="text-[10px] uppercase tracking-wider text-[#64748B]">
            Avg Measured RTT
          </span>
          <p className="mt-1 font-mono-tabular text-lg font-semibold text-[#38BDF8]">
            {summary.avgRttMs !== null ? `${summary.avgRttMs} ms` : "—"}
          </p>
        </div>

        <div className="rounded-xl border border-slate-400/15 bg-[#0F131A]/90 px-4 py-3">
          <span className="text-[10px] uppercase tracking-wider text-[#64748B]">
            Most Recent
          </span>
          <p className="mt-1 truncate font-mono-tabular text-xs font-medium text-[#CBD5E1]">
            {summary.mostRecent
              ? `${formatTimestampTime(summary.mostRecent.timestamp)} · ${summary.mostRecent.method}`
              : "None"}
          </p>
          {summary.statusDist.length > 0 ? (
            <div className="mt-1.5 flex flex-wrap gap-1 font-mono-tabular text-[10px]">
              {summary.statusDist.map(([code, count]) => (
                <span
                  key={code}
                  className="rounded border border-slate-400/20 bg-[#161B24] px-1.5 py-0.5 text-[#94A3B8]"
                >
                  {code}: {count}
                </span>
              ))}
            </div>
          ) : null}
        </div>
      </section>

      {/* Main Split: Request List (left) & Selected Request Details (right) */}
      <div className="grid gap-5 xl:grid-cols-12 xl:items-start">
        <section
          aria-label="Captured client request log"
          className="min-w-0 rounded-xl border border-slate-400/15 bg-[#0F131A]/95 p-4 sm:p-5 space-y-4 xl:col-span-7"
        >
          {/* Filters */}
          <div className="grid gap-2.5 sm:grid-cols-3">
            <div>
              <label htmlFor="telemetry-method-filter" className="block text-[11px] text-[#94A3B8]">
                Method
              </label>
              <select
                id="telemetry-method-filter"
                value={methodFilter}
                onChange={(e) => setMethodFilter(e.target.value)}
                className="mt-1 h-8 w-full rounded-lg border border-slate-400/20 bg-[#090B0F] px-2.5 font-mono-tabular text-xs text-[#F1F5F9] focus:border-[#38BDF8]/60 focus:outline-none"
              >
                <option value="ALL">ALL</option>
                <option value="GET">GET</option>
                <option value="POST">POST</option>
                <option value="DELETE">DELETE</option>
                <option value="PUT">PUT</option>
                <option value="PATCH">PATCH</option>
              </select>
            </div>

            <div>
              <label htmlFor="telemetry-status-filter" className="block text-[11px] text-[#94A3B8]">
                Outcome
              </label>
              <select
                id="telemetry-status-filter"
                value={statusFilter}
                onChange={(e) => setStatusFilter(e.target.value as StatusFilter)}
                className="mt-1 h-8 w-full rounded-lg border border-slate-400/20 bg-[#090B0F] px-2.5 text-xs text-[#F1F5F9] focus:border-[#38BDF8]/60 focus:outline-none"
              >
                <option value="all">All outcomes</option>
                <option value="2xx">Succeeded</option>
                <option value="failed">Failed</option>
              </select>
            </div>

            <div>
              <label htmlFor="telemetry-endpoint-filter" className="block text-[11px] text-[#94A3B8]">
                Endpoint Filter
              </label>
              <input
                id="telemetry-endpoint-filter"
                type="text"
                value={endpointFilter}
                onChange={(e) => setEndpointFilter(e.target.value)}
                placeholder="/api/proxy/v1/..."
                className="mt-1 h-8 w-full rounded-lg border border-slate-400/20 bg-[#090B0F] px-2.5 font-mono-tabular text-xs text-[#F1F5F9] placeholder:text-[#64748B] focus:border-[#38BDF8]/60 focus:outline-none"
              />
            </div>
          </div>

          {traces.length === 0 ? (
            <div className="rounded-lg border border-dashed border-slate-400/20 bg-[#161B24]/40 p-6 text-center space-y-1.5">
              <Clock className="mx-auto h-5 w-5 text-[#64748B]" />
              <p className="text-xs font-medium text-[#CBD5E1]">No Client Requests Captured Yet</p>
              <p className="text-[11px] text-[#94A3B8]">
                Navigate to any workspace or execute an API request; captured browser telemetry will
                appear here automatically.
              </p>
            </div>
          ) : filteredTraces.length === 0 ? (
            <p className="rounded-lg border border-dashed border-slate-400/20 bg-[#161B24]/40 p-4 text-center text-xs text-[#94A3B8]">
              No captured requests match the current filter criteria.
            </p>
          ) : (
            <ul className="max-h-[480px] space-y-2 overflow-y-auto pr-1">
              {filteredTraces.map((trace) => {
                const ok = isTraceSuccessful(trace);
                const selected = selectedTrace?.id === trace.id;
                return (
                  <li key={trace.id}>
                    <button
                      type="button"
                      onClick={() => setSelectedId(trace.id)}
                      className={
                        selected
                          ? "w-full rounded-lg border border-[#38BDF8]/45 bg-[#38BDF8]/10 p-3 text-left space-y-1.5 transition-colors"
                          : "w-full rounded-lg border border-slate-400/15 bg-[#161B24]/60 p-3 text-left space-y-1.5 transition-colors hover:border-slate-400/30"
                      }
                    >
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <div className="flex min-w-0 items-center gap-2 font-mono-tabular text-xs">
                          <Badge variant={ok ? "emerald" : "crimson"}>
                            {ok ? "OK" : "ERR"} · {trace.status || "NET"}
                          </Badge>
                          <span className="font-semibold text-[#38BDF8]">{trace.method}</span>
                          <span className="truncate text-[#F1F5F9]">{trace.path}</span>
                        </div>
                        <span className="shrink-0 font-mono-tabular text-[11px] text-[#CBD5E1]">
                          {trace.durationMs} ms
                        </span>
                      </div>

                      <div className="flex flex-wrap items-center justify-between gap-2 font-mono-tabular text-[10px] text-[#64748B]">
                        <span>{formatTimestampTime(trace.timestamp)}</span>
                        <span className="truncate max-w-full">
                          {trace.executionId ? `exec:${trace.executionId.slice(0, 12)}` : "exec:—"}{" "}
                          · {trace.traceId ? `trace:${trace.traceId.slice(0, 12)}` : "trace:—"}
                        </span>
                      </div>
                    </button>
                  </li>
                );
              })}
            </ul>
          )}
        </section>

        {/* Right: Request Details Inspector */}
        <section
          aria-label="Selected request details"
          className="min-w-0 rounded-xl border border-slate-400/15 bg-[#0F131A]/95 p-4 sm:p-5 space-y-4 xl:col-span-5"
        >
          <div className="border-b border-slate-400/15 pb-3">
            <h2 className="text-sm font-semibold text-[#F1F5F9]">Request Detail Inspector</h2>
            <p className="text-[11px] text-[#64748B]">
              Non-sensitive client &amp; response metadata (Authorization, cookies &amp; API keys are
              excluded)
            </p>
          </div>

          {!selectedTrace ? (
            <p className="rounded-lg border border-dashed border-slate-400/20 bg-[#161B24]/40 p-5 text-center text-xs text-[#94A3B8]">
              Select a captured request row to inspect headers, timing, and error context.
            </p>
          ) : (
            <div className="space-y-3.5 text-xs">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <Badge variant={isTraceSuccessful(selectedTrace) ? "emerald" : "crimson"}>
                  {isTraceSuccessful(selectedTrace) ? "Success" : "Failed"} (HTTP{" "}
                  {selectedTrace.status || "ERR"})
                </Badge>
                <Badge variant="neutral" className="font-mono-tabular">
                  {selectedTrace.durationMs} ms RTT
                </Badge>
              </div>

              <div className="rounded-lg border border-slate-400/15 bg-[#090B0F] p-3 font-mono-tabular space-y-1">
                <span className="text-[10px] uppercase tracking-wider text-[#64748B]">
                  Endpoint
                </span>
                <p className="break-all text-[#F1F5F9]">
                  {selectedTrace.method} {selectedTrace.path}
                </p>
              </div>

              <dl className="grid gap-2.5 rounded-lg border border-slate-400/15 bg-[#161B24]/50 p-3 font-mono-tabular text-[11px]">
                <div>
                  <dt className="text-[10px] uppercase tracking-wider text-[#64748B]">Started</dt>
                  <dd className="text-[#CBD5E1]">
                    {selectedTrace.startedAt ?? selectedTrace.timestamp}
                  </dd>
                </div>
                <div>
                  <dt className="text-[10px] uppercase tracking-wider text-[#64748B]">Completed</dt>
                  <dd className="text-[#CBD5E1]">{selectedTrace.completedAt ?? "—"}</dd>
                </div>
                <div>
                  <dt className="text-[10px] uppercase tracking-wider text-[#64748B]">
                    Request Metadata
                  </dt>
                  <dd className="break-words text-[#CBD5E1]">
                    {selectedTrace.requestSummary ?? "No request body"}
                  </dd>
                </div>
                <div>
                  <dt className="text-[10px] uppercase tracking-wider text-[#64748B]">
                    Response Metadata
                  </dt>
                  <dd className="text-[#CBD5E1]">
                    content-type: {selectedTrace.responseContentType ?? "—"} · rate-limit:{" "}
                    {selectedTrace.rateLimitRemaining !== null &&
                    selectedTrace.rateLimitLimit !== null
                      ? `${selectedTrace.rateLimitRemaining}/${selectedTrace.rateLimitLimit}`
                      : "—"}
                    {selectedTrace.retryAfterSeconds !== null &&
                    selectedTrace.retryAfterSeconds !== undefined
                      ? ` · retry-after: ${selectedTrace.retryAfterSeconds}s`
                      : ""}
                  </dd>
                </div>
              </dl>

              {/* Correlation IDs */}
              <div className="space-y-2 rounded-lg border border-slate-400/15 bg-[#090B0F] p-3 font-mono-tabular text-[11px]">
                <div className="flex items-center justify-between gap-2">
                  <span className="text-[10px] uppercase tracking-wider text-[#94A3B8]">
                    Correlation Headers
                  </span>
                  <CopyButton
                    value={`X-Execution-ID: ${selectedTrace.executionId ?? "—"}\nX-Trace-ID: ${selectedTrace.traceId ?? "—"}`}
                    label="Copy request correlation IDs"
                    compact
                  />
                </div>
                <p className="break-all text-[#CBD5E1]">
                  X-Execution-ID: {selectedTrace.executionId ?? "—"}
                </p>
                <p className="break-all text-[#CBD5E1]">
                  X-Trace-ID: {selectedTrace.traceId ?? "—"}
                </p>
              </div>

              {selectedTrace.errorMessage ? (
                <div className="rounded-lg border border-[#EF4444]/35 bg-[#EF4444]/10 p-3 text-xs text-[#FCA5A5] break-words">
                  <span className="block font-semibold">Error Detail</span>
                  <span>{selectedTrace.errorMessage}</span>
                </div>
              ) : null}
            </div>
          )}
        </section>
      </div>
    </motion.div>
  );
}
