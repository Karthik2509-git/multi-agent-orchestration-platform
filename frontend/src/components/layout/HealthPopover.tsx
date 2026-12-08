"use client";

import { useEffect, useRef, useState } from "react";
import { Activity, AlertTriangle, CheckCircle2, RefreshCw, Server, XCircle } from "lucide-react";
import type { HealthResponse } from "@/lib/api/schemas";
import { cn, formatTimestampTime } from "@/lib/utils";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";

interface HealthPopoverProps {
  health: HealthResponse | undefined;
  isLoading: boolean;
  isFetching: boolean;
  error: Error | null;
  onRefresh: () => void;
}

function getStatusAppearance(status: string | undefined, hasError: boolean) {
  if (hasError) {
    return {
      label: "Unreachable",
      dotClass: "bg-[#EF4444]",
      badgeVariant: "crimson" as const,
      icon: XCircle,
    };
  }
  if (!status) {
    return {
      label: "Probing",
      dotClass: "bg-[#64748B] animate-pulse motion-reduce:animate-none",
      badgeVariant: "neutral" as const,
      icon: Activity,
    };
  }
  const normalized = status.toLowerCase();
  if (normalized === "healthy" || normalized === "ok") {
    return {
      label: "Healthy",
      dotClass: "bg-[#22C55E]",
      badgeVariant: "emerald" as const,
      icon: CheckCircle2,
    };
  }
  if (normalized === "degraded") {
    return {
      label: "Degraded",
      dotClass: "bg-[#F59E0B]",
      badgeVariant: "amber" as const,
      icon: AlertTriangle,
    };
  }
  return {
    label: status,
    dotClass: "bg-[#EF4444]",
    badgeVariant: "crimson" as const,
    icon: XCircle,
  };
}

function getDependencyTone(value: string) {
  const normalized = value.toLowerCase();
  if (
    normalized === "ok" ||
    normalized === "healthy" ||
    normalized === "active" ||
    normalized.includes("ok") ||
    normalized.includes("ready")
  ) {
    return "emerald" as const;
  }
  if (normalized.includes("degraded") || normalized.includes("memory") || normalized.includes("disabled")) {
    return "amber" as const;
  }
  if (normalized.includes("error") || normalized.includes("down") || normalized.includes("unavailable")) {
    return "crimson" as const;
  }
  return "neutral" as const;
}

export function HealthPopover({
  health,
  isLoading,
  isFetching,
  error,
  onRefresh,
}: HealthPopoverProps) {
  const [open, setOpen] = useState(false);
  const triggerRef = useRef<HTMLButtonElement>(null);
  const refreshBtnRef = useRef<HTMLButtonElement>(null);
  const wasOpenRef = useRef(false);

  const appearance = getStatusAppearance(health?.status, Boolean(error));
  const StatusIcon = appearance.icon;
  const dependencyEntries = Object.entries(health?.dependencies ?? {});

  useEffect(() => {
    if (!open) {
      if (wasOpenRef.current) {
        triggerRef.current?.focus();
      }
      wasOpenRef.current = false;
      return;
    }

    wasOpenRef.current = true;
    refreshBtnRef.current?.focus();

    function handleKeyDown(event: KeyboardEvent) {
      if (event.key === "Escape") {
        event.preventDefault();
        setOpen(false);
      }
    }

    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, [open]);

  return (
    <div className="relative">
      <button
        ref={triggerRef}
        type="button"
        onClick={() => setOpen((prev) => !prev)}
        aria-expanded={open}
        aria-haspopup="dialog"
        aria-label={`Backend health status: ${appearance.label}`}
        className="flex items-center gap-2 rounded-lg border border-slate-400/20 bg-[#161B24] px-2.5 py-1.5 text-xs font-medium text-[#F1F5F9] transition-colors hover:border-slate-400/35 hover:bg-[#1E2532] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#38BDF8]/60"
      >
        <span className={cn("h-2 w-2 rounded-full", appearance.dotClass)} aria-hidden="true" />
        <span className="hidden sm:inline">{appearance.label}</span>
        {health?.environment ? (
          <span className="hidden lg:inline rounded bg-[#0F131A] px-1.5 py-0.5 font-mono-tabular text-[10px] text-[#94A3B8]">
            {health.environment}
          </span>
        ) : null}
      </button>

      {open ? (
        <>
          <div
            className="fixed inset-0 z-30"
            onClick={() => setOpen(false)}
            aria-hidden="true"
          />
          <div
            role="dialog"
            aria-label="Backend readiness and dependency details"
            className="absolute right-0 top-11 z-40 w-80 sm:w-96 rounded-xl border border-slate-400/20 bg-[#0F131A] p-4 shadow-2xl shadow-black/70"
          >
            <div className="flex items-start justify-between gap-3 border-b border-slate-400/15 pb-3">
              <div>
                <div className="flex items-center gap-2">
                  <Server className="h-4 w-4 text-[#38BDF8]" />
                  <span className="text-sm font-semibold text-[#F1F5F9]">
                    {health?.app_name ?? "FastAPI Backend"}
                  </span>
                </div>
                <p className="mt-1 font-mono-tabular text-[11px] text-[#94A3B8]">
                  {health
                    ? `v${health.version} · env: ${health.environment}`
                    : isLoading
                      ? "Probing /api/proxy/v1/health..."
                      : "Health probe failed"}
                </p>
              </div>
              <Badge variant={appearance.badgeVariant}>
                <StatusIcon className="h-3 w-3" />
                {appearance.label}
              </Badge>
            </div>

            {error ? (
              <div className="mt-3 rounded-lg border border-[#EF4444]/30 bg-[#EF4444]/10 p-3 text-xs text-[#FCA5A5]">
                <p className="font-medium">Unable to reach FastAPI readiness endpoint</p>
                <p className="mt-1 text-[#FCA5A5]/85">{error.message}</p>
              </div>
            ) : null}

            <div className="mt-3">
              <div className="flex items-center justify-between text-[11px] uppercase tracking-wider text-[#64748B]">
                <span>Dependency Probes</span>
                <span className="font-mono-tabular">
                  {health?.timestamp ? formatTimestampTime(health.timestamp) : "--:--:--"}
                </span>
              </div>

              {dependencyEntries.length > 0 ? (
                <ul className="mt-2 space-y-1.5">
                  {dependencyEntries.map(([name, state]) => (
                    <li
                      key={name}
                      className="flex items-center justify-between rounded-lg border border-slate-400/10 bg-[#161B24]/80 px-2.5 py-1.5 text-xs"
                    >
                      <span className="font-mono-tabular text-[#CBD5E1]">{name}</span>
                      <Badge variant={getDependencyTone(state)} className="font-mono-tabular">
                        {state}
                      </Badge>
                    </li>
                  ))}
                </ul>
              ) : (
                <p className="mt-2 rounded-lg border border-slate-400/10 bg-[#161B24]/50 px-3 py-2 text-xs text-[#94A3B8]">
                  {isLoading
                    ? "Waiting for dependency breakdown..."
                    : "No dependency map returned by upstream health probe."}
                </p>
              )}
            </div>

            <div className="mt-3 flex items-center justify-between border-t border-slate-400/15 pt-3">
              <span className="font-mono-tabular text-[11px] text-[#64748B]">
                GET /api/proxy/v1/health
              </span>
              <Button
                ref={refreshBtnRef}
                type="button"
                variant="secondary"
                size="sm"
                onClick={onRefresh}
                disabled={isFetching}
              >
                <RefreshCw
                  className={cn(
                    "h-3.5 w-3.5",
                    isFetching && "animate-spin motion-reduce:animate-none",
                  )}
                />
                Re-probe
              </Button>
            </div>
          </div>
        </>
      ) : null}
    </div>
  );
}
