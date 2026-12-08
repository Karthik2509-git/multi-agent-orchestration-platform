"use client";

import { useState, type FormEvent } from "react";
import { AlertTriangle, Cpu, Play, RotateCcw, Sparkles } from "lucide-react";
import { ApiClientError } from "@/lib/api/client";
import { AgentRunRequestSchema, OrchestrationRunRequestSchema } from "@/lib/api/schemas";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";

export type StudioExecutionMode = "orchestration" | "agent";

interface TaskComposerProps {
  mode: StudioExecutionMode;
  activeThreadId: string;
  onChangeThreadId: (threadId: string) => void;
  isRunning: boolean;
  elapsedSeconds: number;
  error: Error | null;
  onRunOrchestration: (payload: {
    task: string;
    thread_id?: string | null;
    scope_id?: string;
    require_human_review?: boolean;
  }) => Promise<void>;
  onRunAgent: (payload: { task: string }) => Promise<void>;
}

export function TaskComposer({
  mode,
  activeThreadId,
  onChangeThreadId,
  isRunning,
  elapsedSeconds,
  error,
  onRunOrchestration,
  onRunAgent,
}: TaskComposerProps) {
  const [task, setTask] = useState("");
  const [scopeId, setScopeId] = useState("default");
  const [requireHumanReview, setRequireHumanReview] = useState(false);
  const [clientError, setClientError] = useState<string | null>(null);

  async function handleSubmit(e: FormEvent) {
    e.preventDefault();
    if (isRunning) {
      return;
    }
    setClientError(null);

    if (mode === "orchestration") {
      const parsed = OrchestrationRunRequestSchema.safeParse({
        task: task.trim(),
        thread_id: activeThreadId.trim() ? activeThreadId.trim() : null,
        scope_id: scopeId.trim() || "default",
        require_human_review: requireHumanReview,
      });
      if (!parsed.success) {
        setClientError(parsed.error.issues[0]?.message ?? "Please enter a valid task.");
        return;
      }
      await onRunOrchestration(parsed.data);
      return;
    }

    const parsedAgent = AgentRunRequestSchema.safeParse({
      task: task.trim(),
    });
    if (!parsedAgent.success) {
      setClientError(
        parsedAgent.error.issues[0]?.message ?? "Single-agent task must be 1–2000 characters.",
      );
      return;
    }
    await onRunAgent(parsedAgent.data);
  }

  const apiError = error instanceof ApiClientError ? error : null;
  const remainingChars = mode === "agent" ? 2000 - task.length : null;

  return (
    <section
      aria-label="Execution task composer"
      className="rounded-xl border border-slate-400/15 bg-[#0F131A]/95 p-4 sm:p-5 space-y-4"
    >
      <div className="flex items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          {mode === "orchestration" ? (
            <Sparkles className="h-4 w-4 text-[#38BDF8]" />
          ) : (
            <Cpu className="h-4 w-4 text-[#A78BFA]" />
          )}
          <div>
            <h2 className="text-sm font-semibold text-[#F1F5F9]">
              {mode === "orchestration"
                ? "Multi-Agent Task Composer"
                : "Single-Agent Task Composer"}
            </h2>
            <p className="font-mono-tabular text-[11px] text-[#64748B]">
              {mode === "orchestration"
                ? "POST /api/v1/orchestration/run"
                : "POST /api/v1/agent/run"}
            </p>
          </div>
        </div>

        {isRunning ? (
          <Badge variant="cyan" className="font-mono-tabular" aria-live="polite">
            Executing · {elapsedSeconds.toFixed(1)}s
          </Badge>
        ) : null}
      </div>

      <form onSubmit={handleSubmit} className="space-y-3.5" noValidate>
        <div className="space-y-1.5">
          <div className="flex items-center justify-between">
            <label htmlFor="studio-task-input" className="text-xs font-medium text-[#CBD5E1]">
              Task Instruction
            </label>
            {remainingChars !== null ? (
              <span
                className={
                  remainingChars < 0
                    ? "font-mono-tabular text-[10px] text-[#F87171]"
                    : "font-mono-tabular text-[10px] text-[#64748B]"
                }
              >
                {task.length}/2000 chars
              </span>
            ) : null}
          </div>
          <textarea
            id="studio-task-input"
            rows={mode === "agent" ? 6 : 4}
            value={task}
            onChange={(e) => {
              setTask(e.target.value);
              if (clientError) {
                setClientError(null);
              }
            }}
            disabled={isRunning}
            placeholder={
              mode === "orchestration"
                ? "e.g., Calculate (1450 * 0.18) + 210 and summarize the financial impact..."
                : "e.g., Calculate (1000 / 8) + 42 using the calculator tool"
            }
            className="w-full rounded-lg border border-slate-400/20 bg-[#090B0F] px-3 py-2.5 text-sm text-[#F1F5F9] placeholder:text-[#64748B] focus:border-[#38BDF8]/60 focus:outline-none disabled:opacity-60"
          />
        </div>

        {mode === "orchestration" ? (
          <div className="space-y-3 rounded-lg border border-slate-400/15 bg-[#161B24]/50 p-3">
            <div className="grid gap-3 sm:grid-cols-2">
              <div className="space-y-1">
                <label htmlFor="composer-thread-id" className="block text-[11px] text-[#94A3B8]">
                  Thread ID (optional)
                </label>
                <input
                  id="composer-thread-id"
                  type="text"
                  value={activeThreadId}
                  onChange={(e) => onChangeThreadId(e.target.value)}
                  disabled={isRunning}
                  placeholder="Auto-generated by backend"
                  className="w-full rounded-md border border-slate-400/20 bg-[#090B0F] px-2.5 py-1.5 font-mono-tabular text-xs text-[#F1F5F9] placeholder:text-[#64748B] focus:border-[#38BDF8]/60 focus:outline-none"
                />
              </div>

              <div className="space-y-1">
                <label htmlFor="composer-scope-id" className="block text-[11px] text-[#94A3B8]">
                  Memory Scope ID
                </label>
                <input
                  id="composer-scope-id"
                  type="text"
                  value={scopeId}
                  onChange={(e) => setScopeId(e.target.value)}
                  disabled={isRunning}
                  placeholder="default"
                  className="w-full rounded-md border border-slate-400/20 bg-[#090B0F] px-2.5 py-1.5 font-mono-tabular text-xs text-[#F1F5F9] placeholder:text-[#64748B] focus:border-[#38BDF8]/60 focus:outline-none"
                />
              </div>
            </div>

            <label
              htmlFor="composer-require-hitl"
              className="flex cursor-pointer items-center gap-2.5 pt-1 text-xs text-[#CBD5E1]"
            >
              <input
                id="composer-require-hitl"
                type="checkbox"
                checked={requireHumanReview}
                onChange={(e) => setRequireHumanReview(e.target.checked)}
                disabled={isRunning}
                className="h-4 w-4 rounded border-slate-400/30 bg-[#090B0F] accent-[#38BDF8]"
              />
              <span>Require human approval gate (`require_human_review`)</span>
            </label>
          </div>
        ) : (
          <div className="rounded-lg border border-slate-400/15 bg-[#161B24]/50 px-3 py-2.5 text-[11px] text-[#94A3B8]">
            Runs the direct <code className="font-mono-tabular text-[#CBD5E1]">ToolCallingAgent</code>{" "}
            loop without supervisor routing and returns per-tool arguments, outputs, errors, and
            durations.
          </div>
        )}

        {clientError ? (
          <p
            role="alert"
            className="rounded-lg border border-[#EF4444]/35 bg-[#EF4444]/10 px-3 py-2 text-xs text-[#FCA5A5]"
          >
            {clientError}
          </p>
        ) : null}

        {apiError ? (
          <div
            role="alert"
            className="flex items-start gap-2 rounded-lg border border-[#EF4444]/35 bg-[#EF4444]/10 px-3 py-2.5 text-xs text-[#FCA5A5]"
          >
            <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" />
            <div className="space-y-0.5">
              <p className="font-semibold">
                {apiError.status === 504
                  ? "Execution Timed Out (HTTP 504)"
                  : apiError.status === 429
                    ? "Rate Limited (HTTP 429)"
                    : `Execution Failed (HTTP ${apiError.status || "ERR"})`}
              </p>
              <p>{apiError.detail}</p>
              {apiError.retryAfterSeconds !== null ? (
                <p className="font-mono-tabular text-[11px]">
                  Retry-After: {apiError.retryAfterSeconds}s
                </p>
              ) : null}
            </div>
          </div>
        ) : null}

        <div className="flex flex-wrap items-center justify-between gap-2 pt-1">
          <Button
            type="button"
            variant="ghost"
            size="sm"
            disabled={isRunning || !task}
            onClick={() => {
              setTask("");
              setClientError(null);
            }}
          >
            <RotateCcw className="h-3.5 w-3.5" />
            Clear
          </Button>

          <Button type="submit" disabled={isRunning}>
            <Play className="h-3.5 w-3.5" />
            {isRunning
              ? mode === "orchestration"
                ? `Orchestrating (${elapsedSeconds.toFixed(1)}s)...`
                : `Running Agent (${elapsedSeconds.toFixed(1)}s)...`
              : mode === "orchestration"
                ? "Run Orchestration"
                : "Run Agent"}
          </Button>
        </div>
      </form>
    </section>
  );
}
