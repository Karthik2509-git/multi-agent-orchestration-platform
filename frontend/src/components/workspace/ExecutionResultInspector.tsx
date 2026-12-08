"use client";

import { useState } from "react";
import { Check, Copy, Database, PauseCircle, ShieldAlert } from "lucide-react";
import type { ApiCallTelemetry } from "@/lib/api/client";
import type { OrchestrationRunResponse, ResumeTaskResponse } from "@/lib/api/schemas";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";

export type NormalizedExecutionResult =
  | { kind: "orchestration"; data: OrchestrationRunResponse; telemetry: ApiCallTelemetry }
  | { kind: "resume"; data: ResumeTaskResponse; telemetry: ApiCallTelemetry };

interface ExecutionResultInspectorProps {
  result: NormalizedExecutionResult | null;
  onInspectHitlThread?: (threadId: string) => void;
}

function CopyButton({ value, label }: { value: string; label: string }) {
  const [copied, setCopied] = useState(false);

  async function handleCopy() {
    if (!navigator.clipboard) {
      return;
    }
    try {
      await navigator.clipboard.writeText(value);
      setCopied(true);
      setTimeout(() => setCopied(false), 1800);
    } catch {
      // Clipboard write unavailable in restricted contexts
    }
  }

  return (
    <Button
      type="button"
      variant="ghost"
      size="sm"
      onClick={() => void handleCopy()}
      aria-label={label}
      className="h-7 px-2 text-[11px]"
    >
      {copied ? (
        <>
          <Check className="h-3 w-3 text-[#22C55E]" />
          Copied
        </>
      ) : (
        <>
          <Copy className="h-3 w-3" />
          Copy
        </>
      )}
    </Button>
  );
}

export function ExecutionResultInspector({
  result,
  onInspectHitlThread,
}: ExecutionResultInspectorProps) {
  if (!result) {
    return (
      <section
        aria-label="Execution result inspector"
        className="rounded-xl border border-dashed border-slate-400/20 bg-[#0F131A]/75 p-6 text-center"
      >
        <p className="text-sm font-medium text-[#CBD5E1]">No Orchestration Output Yet</p>
        <p className="mt-1 text-xs text-[#64748B]">
          Submit a task through the Task Composer to inspect real synthesized answers, execution
          timing, visited agents, memory citations, and correlation headers.
        </p>
      </section>
    );
  }

  const { data, telemetry } = result;
  const normalizedStatus = data.status.toLowerCase();
  const statusVariant =
    normalizedStatus === "completed"
      ? "emerald"
      : normalizedStatus === "interrupted"
        ? "amber"
        : "crimson";

  const taskText = result.kind === "orchestration" ? result.data.task : `Resumed thread ${data.thread_id}`;
  const memoriesUsed = result.kind === "orchestration" ? result.data.memories_used : [];
  const pendingApproval = data.pending_approval;
  const threadId = data.thread_id ?? null;

  const correlationText = [
    `X-Execution-ID: ${telemetry.executionId ?? "—"}`,
    `X-Trace-ID: ${telemetry.traceId ?? "—"}`,
  ].join("\n");

  return (
    <section
      aria-label="Execution result inspector"
      className="min-w-0 max-w-full rounded-xl border border-slate-400/15 bg-[#0F131A]/95 p-4 sm:p-5 space-y-5"
    >
      {/* Top status summary */}
      <div className="flex flex-wrap items-start justify-between gap-3 border-b border-slate-400/15 pb-4">
        <div className="min-w-0 flex-1 space-y-1">
          <div className="flex flex-wrap items-center gap-2">
            <Badge variant={statusVariant}>{data.status}</Badge>
            <Badge variant="neutral" className="font-mono-tabular">
              {data.execution_time_seconds.toFixed(3)}s server
            </Badge>
            <Badge variant="neutral" className="font-mono-tabular">
              {telemetry.durationMs} ms RTT
            </Badge>
            {result.kind === "resume" ? <Badge variant="violet">HITL Resumed</Badge> : null}
          </div>
          <p className="text-xs text-[#94A3B8] break-words">
            <span className="font-semibold text-[#CBD5E1]">Task: </span>
            {taskText}
          </p>
        </div>

        <CopyButton
          value={JSON.stringify(data, null, 2)}
          label="Copy full execution result JSON"
        />
      </div>

      {/* Answer */}
      <div className="min-w-0 space-y-2">
        <div className="flex items-center justify-between gap-2">
          <h4 className="text-xs font-semibold uppercase tracking-wider text-[#94A3B8]">
            Synthesized Answer
          </h4>
          <CopyButton value={data.answer} label="Copy synthesized answer" />
        </div>
        <div className="max-h-72 overflow-y-auto whitespace-pre-wrap break-words rounded-lg border border-slate-400/15 bg-[#090B0F] p-3.5 text-sm leading-relaxed text-[#F1F5F9]">
          {data.answer}
        </div>
      </div>

      {/* Metadata & Agents Grid */}
      <div className="grid min-w-0 gap-3 sm:grid-cols-2">
        <div className="min-w-0 rounded-lg border border-slate-400/15 bg-[#161B24]/70 p-3 space-y-2">
          <div className="flex items-center justify-between gap-2">
            <span className="text-[11px] uppercase tracking-wider text-[#94A3B8]">Thread ID</span>
            {threadId ? <CopyButton value={threadId} label="Copy thread ID" /> : null}
          </div>
          <p className="break-all font-mono-tabular text-xs text-[#F1F5F9]">
            {threadId ?? "Not returned"}
          </p>
          {threadId && onInspectHitlThread ? (
            <Button
              type="button"
              variant="outline"
              size="sm"
              onClick={() => onInspectHitlThread(threadId)}
              className="h-7 px-2 text-[11px]"
            >
              Inspect Thread HITL Gate
            </Button>
          ) : null}
        </div>

        <div className="min-w-0 rounded-lg border border-slate-400/15 bg-[#161B24]/70 p-3 space-y-2">
          <span className="block text-[11px] uppercase tracking-wider text-[#94A3B8]">
            Agents Used ({data.agents_used.length})
          </span>
          {data.agents_used.length > 0 ? (
            <div className="flex flex-wrap gap-1.5">
              {data.agents_used.map((agent, idx) => (
                <Badge key={`${agent}-${idx}`} variant="emerald" className="font-mono-tabular">
                  {agent}
                </Badge>
              ))}
            </div>
          ) : (
            <p className="text-xs text-[#94A3B8]">None recorded in response.</p>
          )}
        </div>
      </div>

      {/* Pending Approval Alert if interrupted */}
      {pendingApproval ? (
        <div className="min-w-0 rounded-lg border border-[#F59E0B]/40 bg-[#F59E0B]/10 p-3.5 space-y-2">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-2 text-xs font-semibold text-[#FBBF24]">
              <PauseCircle className="h-4 w-4 shrink-0" />
              Pending HITL Approval Required
            </div>
            <CopyButton
              value={JSON.stringify(pendingApproval, null, 2)}
              label="Copy pending approval JSON"
            />
          </div>
          <pre className="w-full max-w-full overflow-x-auto whitespace-pre-wrap [overflow-wrap:anywhere] rounded bg-[#090B0F] p-2.5 font-mono-tabular text-[11px] leading-relaxed text-[#FDE68A]">
            {JSON.stringify(pendingApproval, null, 2)}
          </pre>
        </div>
      ) : null}

      {/* Memories Used */}
      <div className="min-w-0 space-y-2">
        <div className="flex items-center justify-between gap-2">
          <div className="flex items-center gap-2 text-xs font-semibold uppercase tracking-wider text-[#94A3B8]">
            <Database className="h-3.5 w-3.5 shrink-0 text-[#A78BFA]" />
            <span>Memories Used ({memoriesUsed.length})</span>
          </div>
          {memoriesUsed.length > 0 ? (
            <CopyButton
              value={JSON.stringify(memoriesUsed, null, 2)}
              label="Copy memories used JSON"
            />
          ) : null}
        </div>
        {memoriesUsed.length > 0 ? (
          <div className="min-w-0 space-y-2">
            {memoriesUsed.map((mem, idx) => (
              <pre
                key={idx}
                className="w-full max-w-full overflow-x-auto whitespace-pre-wrap [overflow-wrap:anywhere] rounded-lg border border-slate-400/15 bg-[#090B0F] p-2.5 font-mono-tabular text-[11px] leading-relaxed text-[#CBD5E1]"
              >
                {JSON.stringify(mem, null, 2)}
              </pre>
            ))}
          </div>
        ) : (
          <p className="rounded-lg border border-slate-400/10 bg-[#161B24]/40 px-3 py-2 text-xs text-[#94A3B8]">
            No long-term memories were injected into planning for this execution.
          </p>
        )}
      </div>

      {/* Correlation & Backend Metadata */}
      <div className="grid min-w-0 gap-4 border-t border-slate-400/15 pt-4 text-xs sm:grid-cols-2">
        <div className="min-w-0 space-y-1.5">
          <div className="flex items-center justify-between gap-2">
            <span className="text-[11px] uppercase tracking-wider text-[#94A3B8]">
              HTTP Correlation Headers
            </span>
            <CopyButton value={correlationText} label="Copy HTTP correlation headers" />
          </div>
          <div className="space-y-1 rounded-lg border border-slate-400/10 bg-[#090B0F] p-2.5 font-mono-tabular text-[11px]">
            <p className="break-all text-[#CBD5E1]">
              {`X-Execution-ID: ${telemetry.executionId ?? "—"}`}
            </p>
            <p className="break-all text-[#CBD5E1]">
              {`X-Trace-ID: ${telemetry.traceId ?? "—"}`}
            </p>
          </div>
        </div>

        <div className="min-w-0 space-y-1.5">
          <div className="flex items-center justify-between gap-2">
            <span className="text-[11px] uppercase tracking-wider text-[#94A3B8]">
              Response Metadata
            </span>
            {data.metadata ? (
              <CopyButton value={JSON.stringify(data.metadata, null, 2)} label="Copy metadata JSON" />
            ) : null}
          </div>
          {data.metadata && Object.keys(data.metadata).length > 0 ? (
            <pre className="w-full max-w-full max-h-40 overflow-auto whitespace-pre-wrap [overflow-wrap:anywhere] rounded-lg border border-slate-400/10 bg-[#090B0F] p-2.5 font-mono-tabular text-[11px] leading-relaxed text-[#CBD5E1]">
              {JSON.stringify(data.metadata, null, 2)}
            </pre>
          ) : (
            <p className="flex items-center gap-1.5 text-xs text-[#94A3B8]">
              <ShieldAlert className="h-3.5 w-3.5 shrink-0" />
              No metadata fields returned.
            </p>
          )}
        </div>
      </div>
    </section>
  );
}
