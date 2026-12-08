"use client";

import { useState, type FormEvent } from "react";
import { AlertTriangle, GitFork, ShieldAlert } from "lucide-react";
import { ApiClientError, type ApiCallTelemetry } from "@/lib/api/client";
import { useReplayOrchestration, useSessionState } from "@/lib/api/hooks";
import {
  ReplayRequestSchema,
  type ReplayModification,
  type ReplayResult,
} from "@/lib/api/schemas";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { CopyButton } from "@/components/ui/copy-button";

interface AdminReplayPanelProps {
  suggestedThreadId: string;
  onSelectThread?: (threadId: string) => void;
}

const ROUTE_OPTIONS = ["", "research", "data", "code", "final"] as const;
const PROVIDER_OPTIONS = ["", "mock", "openrouter", "gemini", "groq", "openai"] as const;

export function AdminReplayPanel({ suggestedThreadId, onSelectThread }: AdminReplayPanelProps) {
  const sessionQuery = useSessionState();
  const replayMutation = useReplayOrchestration();

  const [sourceThreadId, setSourceThreadId] = useState(suggestedThreadId);
  const [taskOverride, setTaskOverride] = useState("");
  const [scopeOverride, setScopeOverride] = useState("");
  const [routeOverride, setRouteOverride] = useState<string>("");
  const [providerOverride, setProviderOverride] = useState<string>("");
  const [modelOverride, setModelOverride] = useState("");
  const [mockToolJson, setMockToolJson] = useState("");
  const [validationError, setValidationError] = useState<string | null>(null);
  const [replayOutput, setReplayOutput] = useState<{
    data: ReplayResult;
    telemetry: ApiCallTelemetry;
  } | null>(null);

  const claims = sessionQuery.data?.unverified_claims;
  const sessionHasCookie = Boolean(sessionQuery.data?.has_token);
  const claimsIndicateNonAdmin = sessionHasCookie && claims !== null && claims !== undefined && !claims.is_admin;

  async function handleSubmit(e: FormEvent) {
    e.preventDefault();
    setValidationError(null);

    let parsedMockTools: ReplayModification["mock_tool_results"] | undefined;
    if (mockToolJson.trim()) {
      try {
        const parsed = JSON.parse(mockToolJson.trim());
        if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) {
          setValidationError("mock_tool_results must be a JSON object keyed by tool name.");
          return;
        }
        parsedMockTools = parsed as ReplayModification["mock_tool_results"];
      } catch {
        setValidationError("mock_tool_results must be valid JSON.");
        return;
      }
    }

    const modifications: ReplayModification = {};
    if (taskOverride.trim()) {
      modifications.task_override = taskOverride.trim();
    }
    if (scopeOverride.trim()) {
      modifications.scope_id_override = scopeOverride.trim();
    }
    if (routeOverride) {
      modifications.supervisor_route_override =
        routeOverride as ReplayModification["supervisor_route_override"];
    }
    if (providerOverride) {
      modifications.model_override = {
        provider: providerOverride as NonNullable<ReplayModification["model_override"]>["provider"],
        model: modelOverride.trim() || null,
      };
    }
    if (parsedMockTools) {
      modifications.mock_tool_results = parsedMockTools;
    }

    const hasMods = Object.keys(modifications).length > 0;
    const candidate = ReplayRequestSchema.safeParse({
      source_thread_id: sourceThreadId.trim(),
      modifications: hasMods ? modifications : null,
    });

    if (!candidate.success) {
      setValidationError(candidate.error.issues[0]?.message ?? "Invalid replay request parameters.");
      return;
    }

    try {
      const res = await replayMutation.mutateAsync(candidate.data);
      setReplayOutput(res);
    } catch {
      // Handled via replayMutation.error below
    }
  }

  const apiError = replayMutation.error instanceof ApiClientError ? replayMutation.error : null;

  return (
    <section
      aria-label="Admin execution fork and replay"
      className="min-w-0 rounded-xl border border-slate-400/15 bg-[#0F131A]/95 p-4 sm:p-5 space-y-4"
    >
      <div className="flex flex-wrap items-start justify-between gap-2 border-b border-slate-400/15 pb-3.5">
        <div className="space-y-1">
          <div className="flex flex-wrap items-center gap-2">
            <GitFork className="h-4 w-4 text-[#A78BFA]" />
            <h2 className="text-sm font-semibold text-[#F1F5F9]">
              Execution Fork &amp; Replay
            </h2>
            <Badge variant="violet" className="font-mono-tabular">
              Admin (`orchestration:replay`)
            </Badge>
          </div>
          <p className="font-mono-tabular text-[11px] text-[#64748B]">
            POST /api/v1/orchestration/replay · Forks a new thread from an existing checkpoint
          </p>
        </div>

        {suggestedThreadId && suggestedThreadId !== sourceThreadId ? (
          <Button
            type="button"
            variant="outline"
            size="sm"
            onClick={() => setSourceThreadId(suggestedThreadId)}
          >
            Use Inspected Thread
          </Button>
        ) : null}
      </div>

      {/* Role notice (convenience only; backend remains authoritative) */}
      <div className="flex items-start gap-2.5 rounded-lg border border-slate-400/15 bg-[#161B24]/60 px-3 py-2.5 text-xs text-[#94A3B8]">
        <ShieldAlert className="mt-0.5 h-4 w-4 shrink-0 text-[#FBBF24]" />
        <div className="space-y-0.5 leading-relaxed">
          <p>
            FastAPI enforces <code className="font-mono-tabular text-[#CBD5E1]">orchestration:replay</code>{" "}
            and source-thread ownership server-side (non-admin callers receive HTTP 403).
          </p>
          {claimsIndicateNonAdmin ? (
            <p className="text-[#FBBF24]">
              Unverified token claims in cookie indicate non-admin role (
              {claims.roles.join(", ") || "none"}). Replay requests will likely be rejected unless
              authenticated with an admin token.
            </p>
          ) : null}
        </div>
      </div>

      <form onSubmit={handleSubmit} className="space-y-3.5" noValidate>
        <div className="space-y-1">
          <label htmlFor="replay-source-thread" className="block text-xs font-medium text-[#CBD5E1]">
            Source Thread ID
          </label>
          <input
            id="replay-source-thread"
            type="text"
            value={sourceThreadId}
            onChange={(e) => setSourceThreadId(e.target.value)}
            placeholder="Existing checkpointed thread_id (1–128 chars)"
            className="w-full rounded-lg border border-slate-400/20 bg-[#090B0F] px-3 py-2 font-mono-tabular text-xs text-[#F1F5F9] placeholder:text-[#64748B] focus:border-[#38BDF8]/60 focus:outline-none"
          />
        </div>

        <div className="grid gap-3 sm:grid-cols-2">
          <div className="space-y-1">
            <label htmlFor="replay-route-override" className="block text-[11px] text-[#94A3B8]">
              Supervisor Route Override (optional)
            </label>
            <select
              id="replay-route-override"
              value={routeOverride}
              onChange={(e) => setRouteOverride(e.target.value)}
              className="w-full rounded-lg border border-slate-400/20 bg-[#090B0F] px-3 py-2 text-xs text-[#F1F5F9] focus:border-[#38BDF8]/60 focus:outline-none"
            >
              {ROUTE_OPTIONS.map((opt) => (
                <option key={opt || "none"} value={opt}>
                  {opt ? opt : "No route override"}
                </option>
              ))}
            </select>
          </div>

          <div className="space-y-1">
            <label htmlFor="replay-scope-override" className="block text-[11px] text-[#94A3B8]">
              Memory Scope Override (optional)
            </label>
            <input
              id="replay-scope-override"
              type="text"
              value={scopeOverride}
              onChange={(e) => setScopeOverride(e.target.value)}
              placeholder="Alphanumeric, hyphens, underscores (max 64)"
              className="w-full rounded-lg border border-slate-400/20 bg-[#090B0F] px-3 py-2 font-mono-tabular text-xs text-[#F1F5F9] placeholder:text-[#64748B] focus:border-[#38BDF8]/60 focus:outline-none"
            />
          </div>
        </div>

        <div className="grid gap-3 sm:grid-cols-2">
          <div className="space-y-1">
            <label htmlFor="replay-provider-override" className="block text-[11px] text-[#94A3B8]">
              Model Provider Override (optional)
            </label>
            <select
              id="replay-provider-override"
              value={providerOverride}
              onChange={(e) => setProviderOverride(e.target.value)}
              className="w-full rounded-lg border border-slate-400/20 bg-[#090B0F] px-3 py-2 text-xs text-[#F1F5F9] focus:border-[#38BDF8]/60 focus:outline-none"
            >
              {PROVIDER_OPTIONS.map((opt) => (
                <option key={opt || "none"} value={opt}>
                  {opt ? opt : "Use active server provider"}
                </option>
              ))}
            </select>
          </div>

          <div className="space-y-1">
            <label htmlFor="replay-model-override" className="block text-[11px] text-[#94A3B8]">
              Model ID Override (optional, max 64 chars)
            </label>
            <input
              id="replay-model-override"
              type="text"
              value={modelOverride}
              onChange={(e) => setModelOverride(e.target.value)}
              disabled={!providerOverride}
              placeholder={providerOverride ? "e.g., mock-model" : "Select a provider first"}
              className="w-full rounded-lg border border-slate-400/20 bg-[#090B0F] px-3 py-2 font-mono-tabular text-xs text-[#F1F5F9] placeholder:text-[#64748B] focus:border-[#38BDF8]/60 focus:outline-none disabled:opacity-50"
            />
          </div>
        </div>

        <div className="space-y-1">
          <label htmlFor="replay-task-override" className="block text-[11px] text-[#94A3B8]">
            Task Override (optional, max 5,000 chars)
          </label>
          <textarea
            id="replay-task-override"
            rows={2}
            value={taskOverride}
            onChange={(e) => setTaskOverride(e.target.value)}
            placeholder="Leave empty to keep original source task instruction..."
            className="w-full rounded-lg border border-slate-400/20 bg-[#090B0F] px-3 py-2 text-xs text-[#F1F5F9] placeholder:text-[#64748B] focus:border-[#38BDF8]/60 focus:outline-none"
          />
        </div>

        <div className="space-y-1">
          <label htmlFor="replay-mock-tools" className="block text-[11px] text-[#94A3B8]">
            Mock Tool Results JSON (optional, e.g. {`{"calculator": {"success": true, "data": {"result": 42}}}`})
          </label>
          <textarea
            id="replay-mock-tools"
            rows={2}
            value={mockToolJson}
            onChange={(e) => setMockToolJson(e.target.value)}
            placeholder='Leave empty unless overriding deterministic tool responses...'
            className="w-full rounded-lg border border-slate-400/20 bg-[#090B0F] px-3 py-2 font-mono-tabular text-xs text-[#F1F5F9] placeholder:text-[#64748B] focus:border-[#38BDF8]/60 focus:outline-none"
          />
        </div>

        {validationError ? (
          <p role="alert" className="rounded-lg border border-[#EF4444]/35 bg-[#EF4444]/10 px-3 py-2 text-xs text-[#FCA5A5]">
            {validationError}
          </p>
        ) : null}

        {apiError ? (
          <div
            role="alert"
            className="flex items-start gap-2 rounded-lg border border-[#EF4444]/35 bg-[#EF4444]/10 px-3 py-2.5 text-xs text-[#FCA5A5]"
          >
            <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" />
            <div className="min-w-0 space-y-0.5">
              <p className="font-semibold">
                Replay Rejected (HTTP {apiError.status || "ERR"})
              </p>
              <p className="break-words">{apiError.detail}</p>
            </div>
          </div>
        ) : null}

        <div className="flex justify-end">
          <Button type="submit" variant="secondary" disabled={replayMutation.isPending}>
            <GitFork className="h-3.5 w-3.5" />
            {replayMutation.isPending ? "Forking Execution..." : "Create Execution Fork"}
          </Button>
        </div>
      </form>

      {replayOutput ? (
        <div
          aria-label="Replay result details"
          className="space-y-3 rounded-lg border border-slate-400/15 bg-[#161B24]/60 p-3.5"
        >
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex flex-wrap items-center gap-2">
              <Badge variant={replayOutput.data.success ? "emerald" : "crimson"}>
                {replayOutput.data.status}
              </Badge>
              {replayOutput.data.execution_time_seconds !== null &&
              replayOutput.data.execution_time_seconds !== undefined ? (
                <Badge variant="neutral" className="font-mono-tabular">
                  {replayOutput.data.execution_time_seconds.toFixed(3)}s server
                </Badge>
              ) : null}
              <Badge variant="neutral" className="font-mono-tabular">
                {replayOutput.telemetry.durationMs} ms RTT
              </Badge>
            </div>
            <CopyButton
              value={JSON.stringify(replayOutput.data, null, 2)}
              label="Copy replay result JSON"
            />
          </div>

          {replayOutput.data.replay_thread_id ? (
            <div className="flex flex-wrap items-center justify-between gap-2 rounded-md border border-slate-400/15 bg-[#090B0F] px-3 py-2 text-xs">
              <div className="min-w-0">
                <span className="text-[10px] uppercase tracking-wider text-[#94A3B8]">
                  Forked Thread ID
                </span>
                <p className="break-all font-mono-tabular text-[#7DD3FC]">
                  {replayOutput.data.replay_thread_id}
                </p>
              </div>
              <div className="flex items-center gap-1.5">
                <CopyButton
                  value={replayOutput.data.replay_thread_id}
                  label="Copy forked thread ID"
                  compact
                />
                {onSelectThread ? (
                  <Button
                    type="button"
                    variant="outline"
                    size="sm"
                    onClick={() => onSelectThread(replayOutput.data.replay_thread_id!)}
                    className="h-7 px-2 text-[11px]"
                  >
                    Inspect Fork
                  </Button>
                ) : null}
              </div>
            </div>
          ) : null}

          {replayOutput.data.answer ? (
            <div className="rounded-md border border-slate-400/10 bg-[#090B0F] p-2.5 text-xs text-[#F1F5F9] whitespace-pre-wrap break-words">
              {replayOutput.data.answer}
            </div>
          ) : null}

          {replayOutput.data.error ? (
            <p className="rounded-md border border-[#EF4444]/30 bg-[#EF4444]/10 p-2.5 text-xs text-[#FCA5A5] break-words">
              {replayOutput.data.error_category ? `[${replayOutput.data.error_category}] ` : ""}
              {replayOutput.data.error}
            </p>
          ) : null}

          <pre className="max-h-48 w-full overflow-auto whitespace-pre-wrap [overflow-wrap:anywhere] rounded-md border border-slate-400/10 bg-[#090B0F] p-2.5 font-mono-tabular text-[11px] text-[#CBD5E1]">
            {JSON.stringify(
              {
                applied_modifications: replayOutput.data.applied_modifications,
                agents_used: replayOutput.data.agents_used,
                is_interrupted: replayOutput.data.is_interrupted,
                pending_approval: replayOutput.data.pending_approval,
                metadata: replayOutput.data.metadata,
              },
              null,
              2,
            )}
          </pre>
        </div>
      ) : null}
    </section>
  );
}
