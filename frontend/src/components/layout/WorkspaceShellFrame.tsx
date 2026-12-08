"use client";

import Link from "next/link";
import { ArrowRight, CheckCircle2, Clock, RefreshCw, ShieldCheck } from "lucide-react";
import { motion } from "motion/react";
import { useBackendHealth, useSessionState } from "@/lib/api/hooks";
import { useStudioStore } from "@/stores/studio-store";
import { formatTimestampTime } from "@/lib/utils";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";

interface RouteShellPreviewProps {
  eyebrow: string;
  title: string;
  summary: string;
  targetIncrement: string;
  plannedEndpoints: string[];
  showRecentTraces?: boolean;
}

export function RouteShellFrame({
  eyebrow,
  title,
  summary,
  targetIncrement,
  plannedEndpoints,
  showRecentTraces = false,
}: RouteShellPreviewProps) {
  const healthQuery = useBackendHealth();
  const sessionQuery = useSessionState();
  const setSessionDialogOpen = useStudioStore((s) => s.setSessionDialogOpen);
  const traces = useStudioStore((s) => s.traces);

  const health = healthQuery.data;
  const session = sessionQuery.data;
  const dependencyEntries = Object.entries(health?.dependencies ?? {});

  const sessionStatusLabel =
    session?.verification_status === "unverified"
      ? "Token Bound (Unverified)"
      : session?.verification_status === "expired"
        ? "Cookie Expired"
        : "No Cookie Bound";

  return (
    <motion.div
      initial={{ opacity: 0, y: 6 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ duration: 0.18 }}
      className="space-y-6"
    >
      {/* Header banner */}
      <section className="rounded-xl border border-slate-400/15 bg-[#0F131A]/90 p-5 sm:p-6">
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div className="max-w-2xl space-y-2">
            <div className="flex items-center gap-2">
              <Badge variant="cyan">{eyebrow}</Badge>
              <Badge variant="neutral" className="font-mono-tabular">
                {targetIncrement}
              </Badge>
            </div>
            <h2 className="text-xl font-semibold tracking-tight text-[#F1F5F9] sm:text-2xl">
              {title}
            </h2>
            <p className="text-sm leading-relaxed text-[#94A3B8]">{summary}</p>
          </div>

          <div className="flex items-center gap-2">
            <Button
              type="button"
              variant="secondary"
              size="sm"
              onClick={() => void healthQuery.refetch()}
              disabled={healthQuery.isFetching}
            >
              <RefreshCw
                className={
                  healthQuery.isFetching
                    ? "h-3.5 w-3.5 animate-spin motion-reduce:animate-none"
                    : "h-3.5 w-3.5"
                }
              />
              Probe Backend
            </Button>
            <Button type="button" size="sm" onClick={() => setSessionDialogOpen(true)}>
              <ShieldCheck className="h-3.5 w-3.5" />
              Session Access
            </Button>
          </div>
        </div>
      </section>

      {/* Live Increment 1 telemetry & BFF verification cards */}
      <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
        {/* Live FastAPI Readiness Card */}
        <section className="rounded-xl border border-slate-400/15 bg-[#0F131A]/90 p-5">
          <div className="flex items-center justify-between">
            <h3 className="text-sm font-semibold text-[#F1F5F9]">Live Backend Readiness</h3>
            <Badge
              variant={
                healthQuery.error
                  ? "crimson"
                  : health?.status === "healthy"
                    ? "emerald"
                    : health
                      ? "amber"
                      : "neutral"
              }
            >
              {healthQuery.error
                ? "Unreachable"
                : health?.status ?? (healthQuery.isLoading ? "Probing" : "Unknown")}
            </Badge>
          </div>

          <p className="mt-1 font-mono-tabular text-xs text-[#64748B]">
            Proxied via GET /api/proxy/v1/health
          </p>

          {health ? (
            <div className="mt-4 space-y-2">
              <div className="flex items-center justify-between text-xs">
                <span className="text-[#94A3B8]">Service</span>
                <span className="font-mono-tabular text-[#F1F5F9]">
                  {health.app_name} v{health.version}
                </span>
              </div>
              <div className="flex items-center justify-between text-xs">
                <span className="text-[#94A3B8]">Environment</span>
                <span className="font-mono-tabular text-[#F1F5F9]">{health.environment}</span>
              </div>
              <div className="flex items-center justify-between text-xs">
                <span className="text-[#94A3B8]">Last Sample</span>
                <span className="font-mono-tabular text-[#F1F5F9]">
                  {formatTimestampTime(health.timestamp)}
                </span>
              </div>
            </div>
          ) : healthQuery.error ? (
            <p className="mt-4 rounded-lg border border-[#EF4444]/30 bg-[#EF4444]/10 p-3 text-xs text-[#FCA5A5]">
              {healthQuery.error.message}
            </p>
          ) : (
            <p className="mt-4 text-xs text-[#94A3B8]">Awaiting backend probe response...</p>
          )}
        </section>

        {/* Dependency Probe Breakdown */}
        <section className="rounded-xl border border-slate-400/15 bg-[#0F131A]/90 p-5">
          <div className="flex items-center justify-between">
            <h3 className="text-sm font-semibold text-[#F1F5F9]">Upstream Dependencies</h3>
            <span className="font-mono-tabular text-xs text-[#64748B]">
              {dependencyEntries.length} reported
            </span>
          </div>
          <p className="mt-1 text-xs text-[#64748B]">
            Rendered verbatim from FastAPI HealthResponse.dependencies
          </p>

          {dependencyEntries.length > 0 ? (
            <div className="mt-4 space-y-2">
              {dependencyEntries.map(([name, state]) => (
                <div
                  key={name}
                  className="flex items-center justify-between rounded-lg border border-slate-400/10 bg-[#161B24]/80 px-3 py-1.5 text-xs"
                >
                  <span className="font-mono-tabular text-[#CBD5E1]">{name}</span>
                  <span className="font-mono-tabular text-[#94A3B8]">{state}</span>
                </div>
              ))}
            </div>
          ) : (
            <div className="mt-4 rounded-lg border border-dashed border-slate-400/20 bg-[#161B24]/40 p-3 text-xs text-[#94A3B8]">
              Connect the live FastAPI server to inspect live checkpointer, vector_store,
              memory_store, llm_provider, mcp, and redis readiness probes.
            </div>
          )}
        </section>

        {/* Contract / Security Scope Card */}
        <section className="rounded-xl border border-slate-400/15 bg-[#0F131A]/90 p-5 md:col-span-2 xl:col-span-1">
          <div className="flex items-center justify-between">
            <h3 className="text-sm font-semibold text-[#F1F5F9]">BFF Security & Endpoints</h3>
            <Badge
              variant={
                session?.verification_status === "unverified"
                  ? "cyan"
                  : session?.verification_status === "expired"
                    ? "crimson"
                    : "neutral"
              }
            >
              {sessionStatusLabel}
            </Badge>
          </div>
          <p className="mt-1 text-xs text-[#64748B]">
            Reconciled backend contracts for {targetIncrement}
          </p>

          <ul className="mt-4 space-y-1.5">
            {plannedEndpoints.map((endpoint) => (
              <li
                key={endpoint}
                className="flex items-center gap-2 rounded-lg border border-slate-400/10 bg-[#161B24]/80 px-3 py-1.5 font-mono-tabular text-xs text-[#CBD5E1]"
              >
                <CheckCircle2 className="h-3.5 w-3.5 shrink-0 text-[#38BDF8]" />
                <span className="truncate">{endpoint}</span>
              </li>
            ))}
          </ul>
        </section>
      </div>

      {/* Live captured HTTP trace feed on Telemetry (or summary link elsewhere) */}
      {showRecentTraces ? (
        <section className="rounded-xl border border-slate-400/15 bg-[#0F131A]/90 p-5">
          <div className="flex items-center justify-between gap-2">
            <div>
              <h3 className="text-sm font-semibold text-[#F1F5F9]">
                Captured HTTP & Correlation Header Log
              </h3>
              <p className="text-xs text-[#64748B]">
                Live requests executed by this browser session with extracted X-Execution-ID,
                X-Trace-ID, and X-RateLimit-* headers.
              </p>
            </div>
            <Badge variant="neutral" className="font-mono-tabular">
              {traces.length} captured
            </Badge>
          </div>

          {traces.length > 0 ? (
            <div className="mt-4 overflow-x-auto">
              <table className="w-full text-left text-xs">
                <thead>
                  <tr className="border-b border-slate-400/15 text-[#64748B]">
                    <th className="pb-2 pr-3 font-medium">Time</th>
                    <th className="pb-2 pr-3 font-medium">Request</th>
                    <th className="pb-2 pr-3 font-medium">Status</th>
                    <th className="pb-2 pr-3 font-medium">Duration</th>
                    <th className="pb-2 pr-3 font-medium">X-Execution-ID</th>
                    <th className="pb-2 font-medium">X-Trace-ID</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-400/10 font-mono-tabular">
                  {traces.map((trace) => (
                    <tr key={trace.id} className="text-[#CBD5E1]">
                      <td className="py-2 pr-3 text-[#64748B]">
                        {formatTimestampTime(trace.timestamp)}
                      </td>
                      <td className="py-2 pr-3">
                        <span className="text-[#38BDF8]">{trace.method}</span> {trace.path}
                      </td>
                      <td className="py-2 pr-3">
                        <Badge variant={trace.status >= 200 && trace.status < 300 ? "emerald" : "crimson"}>
                          {trace.status || "ERR"}
                        </Badge>
                      </td>
                      <td className="py-2 pr-3">{trace.durationMs} ms</td>
                      <td className="py-2 pr-3 text-[#94A3B8]">{trace.executionId ?? "—"}</td>
                      <td className="py-2 text-[#94A3B8]">{trace.traceId ?? "—"}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : (
            <div className="mt-4 flex items-center gap-2 rounded-lg border border-dashed border-slate-400/20 bg-[#161B24]/40 p-4 text-xs text-[#94A3B8]">
              <Clock className="h-4 w-4 text-[#64748B]" />
              No HTTP requests captured yet in this store snapshot. Click Probe Backend to capture
              live telemetry.
            </div>
          )}
        </section>
      ) : (
        <div className="flex items-center justify-between rounded-xl border border-slate-400/15 bg-[#0F131A]/75 px-5 py-3.5 text-xs text-[#94A3B8]">
          <span>
            Inspect real captured requests, correlation headers, and rate-limit headroom in Runtime
            Telemetry.
          </span>
          <Link
            href="/telemetry"
            className="inline-flex items-center gap-1.5 font-medium text-[#38BDF8] hover:text-[#7DD3FC]"
          >
            Open Telemetry
            <ArrowRight className="h-3.5 w-3.5" />
          </Link>
        </div>
      )}
    </motion.div>
  );
}
