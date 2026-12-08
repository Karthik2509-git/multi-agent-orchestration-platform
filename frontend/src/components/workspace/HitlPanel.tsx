"use client";

import { useState, type FormEvent } from "react";
import { CheckCircle2, PauseCircle, RefreshCw, ShieldCheck } from "lucide-react";
import { ApiClientError } from "@/lib/api/client";
import { usePendingApproval, useResumeHitlTask } from "@/lib/api/hooks";
import type { ApprovalDecision, ResumeTaskRequest } from "@/lib/api/schemas";
import type { NormalizedExecutionResult } from "@/components/workspace/ExecutionResultInspector";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";

interface HitlPanelProps {
  inspectedThreadId: string;
  onSelectThreadToInspect: (threadId: string) => void;
  onResumed?: (resumed: NormalizedExecutionResult) => void;
}

export function HitlPanel({
  inspectedThreadId,
  onSelectThreadToInspect,
  onResumed,
}: HitlPanelProps) {
  const [threadInput, setThreadInput] = useState(inspectedThreadId);
  const [decision, setDecision] = useState<ApprovalDecision>("approve");
  const [feedback, setFeedback] = useState("");
  const [modifiedActionJson, setModifiedActionJson] = useState("{}");
  const [overrideOutput, setOverrideOutput] = useState("");
  const [validationError, setValidationError] = useState<string | null>(null);

  const pendingQuery = usePendingApproval(inspectedThreadId);
  const resumeMutation = useResumeHitlTask();

  // Keep input synchronized if parent triggers HITL inspection on a newly interrupted run
  const [lastSyncedProp, setLastSyncedProp] = useState(inspectedThreadId);
  if (inspectedThreadId !== lastSyncedProp) {
    setLastSyncedProp(inspectedThreadId);
    setThreadInput(inspectedThreadId);
  }

  function handleInspectSubmit(e: FormEvent) {
    e.preventDefault();
    setValidationError(null);
    const trimmed = threadInput.trim();
    if (!trimmed) {
      setValidationError("Enter a known thread_id to inspect pending HITL approval.");
      return;
    }
    if (trimmed === inspectedThreadId) {
      void pendingQuery.refetch();
    } else {
      onSelectThreadToInspect(trimmed);
    }
  }

  async function handleResumeSubmit(e: FormEvent) {
    e.preventDefault();
    setValidationError(null);

    const targetThread = inspectedThreadId.trim();
    if (!targetThread) {
      setValidationError("No target thread_id selected for HITL resume.");
      return;
    }

    let parsedModifiedAction: Record<string, unknown> | undefined;
    if (decision === "modify") {
      try {
        const parsed = JSON.parse(modifiedActionJson);
        if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) {
          setValidationError("Modified action payload must be a JSON object.");
          return;
        }
        parsedModifiedAction = parsed as Record<string, unknown>;
      } catch {
        setValidationError("Modified action must be valid JSON.");
        return;
      }
    }

    const request = pendingQuery.data?.data.request;
    const payload: ResumeTaskRequest = {
      decision,
      feedback: feedback.trim() || undefined,
      modified_action: parsedModifiedAction,
      override_output:
        decision === "take_over" ? overrideOutput.trim() || undefined : undefined,
      interrupt_id: request?.interrupt_id,
    };

    try {
      const res = await resumeMutation.mutateAsync({ threadId: targetThread, payload });
      setFeedback("");
      setOverrideOutput("");
      onResumed?.({ kind: "resume", data: res.data, telemetry: res.telemetry });
    } catch {
      // Error surfaced via resumeMutation.error below
    }
  }

  const pendingData = pendingQuery.data?.data;
  const activeRequest = pendingData?.has_pending_approval ? pendingData.request : null;
  const queryError = pendingQuery.error instanceof ApiClientError ? pendingQuery.error : null;
  const resumeError = resumeMutation.error instanceof ApiClientError ? resumeMutation.error : null;

  return (
    <section
      aria-label="Human-in-the-loop approval inspector"
      className="min-w-0 max-w-full rounded-xl border border-slate-400/15 bg-[#0F131A]/95 p-4 sm:p-5 space-y-4"
    >
      <div className="flex items-start justify-between gap-2">
        <div className="space-y-1">
          <div className="flex items-center gap-2">
            <ShieldCheck className="h-4 w-4 text-[#F59E0B]" />
            <h3 className="text-sm font-semibold text-[#F1F5F9]">HITL Thread Gate</h3>
          </div>
          <p className="text-[11px] text-[#64748B]">
            Inspect a known <code className="font-mono-tabular">thread_id</code> via{" "}
            <code className="font-mono-tabular">GET /api/v1/hitl/pending/{"{thread_id}"}</code>.
          </p>
        </div>
        {inspectedThreadId ? (
          <Button
            type="button"
            variant="ghost"
            size="sm"
            onClick={() => void pendingQuery.refetch()}
            disabled={pendingQuery.isFetching}
            aria-label="Refresh HITL pending state"
          >
            <RefreshCw
              className={
                pendingQuery.isFetching
                  ? "h-3.5 w-3.5 animate-spin motion-reduce:animate-none"
                  : "h-3.5 w-3.5"
              }
            />
          </Button>
        ) : null}
      </div>

      {/* Inspect form */}
      <form onSubmit={handleInspectSubmit} className="flex min-w-0 gap-2">
        <label htmlFor="hitl-thread-input" className="sr-only">
          Known Thread ID for HITL inspection
        </label>
        <input
          id="hitl-thread-input"
          type="text"
          value={threadInput}
          onChange={(e) => setThreadInput(e.target.value)}
          placeholder="Known thread_id (e.g. from paused run)"
          className="h-8 min-w-0 flex-1 rounded-lg border border-slate-400/20 bg-[#090B0F] px-3 py-1.5 font-mono-tabular text-xs text-[#F1F5F9] placeholder:text-[#64748B] focus:border-[#38BDF8]/60 focus:outline-none sm:h-auto"
        />
        <Button
          type="submit"
          variant="secondary"
          size="sm"
          disabled={pendingQuery.isFetching}
          className="h-8 shrink-0 px-3 sm:h-auto sm:px-3"
        >
          Inspect
        </Button>
      </form>

      {validationError ? (
        <p role="alert" className="rounded-lg border border-[#EF4444]/30 bg-[#EF4444]/10 px-3 py-2 text-xs text-[#FCA5A5]">
          {validationError}
        </p>
      ) : null}

      {queryError ? (
        <p role="alert" className="rounded-lg border border-[#EF4444]/30 bg-[#EF4444]/10 px-3 py-2 text-xs text-[#FCA5A5]">
          HTTP {queryError.status || "ERR"}: {queryError.detail}
        </p>
      ) : null}

      {!inspectedThreadId ? (
        <p className="rounded-lg border border-dashed border-slate-400/20 bg-[#161B24]/40 px-3 py-2.5 text-xs text-[#94A3B8]">
          No thread selected. Run a workflow or enter a known <code className="font-mono-tabular">thread_id</code>{" "}
          to check for paused human approvals (no global discovery endpoint exists).
        </p>
      ) : pendingQuery.isLoading ? (
        <p className="text-xs text-[#94A3B8]">Checking checkpoint for pending approval...</p>
      ) : pendingData && !pendingData.has_pending_approval ? (
        <div className="flex items-center gap-2 rounded-lg border border-[#22C55E]/25 bg-[#22C55E]/10 px-3 py-2.5 text-xs text-[#86EFAC] min-w-0">
          <CheckCircle2 className="h-4 w-4 shrink-0" />
          <span className="min-w-0 break-words">
            Thread <code className="break-all font-mono-tabular">{pendingData.thread_id}</code> has no
            pending approval.
          </span>
        </div>
      ) : activeRequest ? (
        <div className="space-y-3 rounded-lg border border-[#F59E0B]/35 bg-[#F59E0B]/5 p-3.5">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <span className="flex items-center gap-1.5 text-xs font-semibold text-[#FBBF24]">
              <PauseCircle className="h-3.5 w-3.5" />
              Approval Required
            </span>
            <div className="flex items-center gap-1.5">
              <Badge variant="amber" className="font-mono-tabular">
                {activeRequest.level}
              </Badge>
              <Badge variant="neutral" className="font-mono-tabular">
                {activeRequest.action_type}
              </Badge>
            </div>
          </div>

          <div className="min-w-0 space-y-1 text-xs">
            <p className="break-words text-[#F1F5F9]">{activeRequest.reason}</p>
            {activeRequest.context_summary ? (
              <p className="break-words text-[#94A3B8]">{activeRequest.context_summary}</p>
            ) : null}
            <p className="break-all font-mono-tabular text-[11px] text-[#94A3B8]">
              interrupt_id: {activeRequest.interrupt_id}
            </p>
          </div>

          {/* Decision form */}
          <form onSubmit={handleResumeSubmit} className="space-y-3 border-t border-slate-400/15 pt-3">
            <div className="space-y-1.5">
              <label htmlFor="hitl-decision-select" className="block text-xs font-medium text-[#CBD5E1]">
                Decision
              </label>
              <select
                id="hitl-decision-select"
                value={decision}
                onChange={(e) => setDecision(e.target.value as ApprovalDecision)}
                className="w-full rounded-lg border border-slate-400/20 bg-[#090B0F] px-3 py-1.5 text-xs text-[#F1F5F9] focus:border-[#38BDF8]/60 focus:outline-none"
              >
                {activeRequest.available_decisions.map((opt) => (
                  <option key={opt} value={opt}>
                    {opt}
                  </option>
                ))}
              </select>
            </div>

            {decision === "modify" ? (
              <div className="space-y-1">
                <label htmlFor="hitl-modified-json" className="block text-xs font-medium text-[#CBD5E1]">
                  Modified Action Parameters (JSON)
                </label>
                <textarea
                  id="hitl-modified-json"
                  rows={3}
                  value={modifiedActionJson}
                  onChange={(e) => setModifiedActionJson(e.target.value)}
                  className="w-full rounded-lg border border-slate-400/20 bg-[#090B0F] px-3 py-2 font-mono-tabular text-xs text-[#F1F5F9] focus:border-[#38BDF8]/60 focus:outline-none"
                />
              </div>
            ) : null}

            {decision === "take_over" ? (
              <div className="space-y-1">
                <label htmlFor="hitl-override-output" className="block text-xs font-medium text-[#CBD5E1]">
                  Override Output
                </label>
                <textarea
                  id="hitl-override-output"
                  rows={2}
                  value={overrideOutput}
                  onChange={(e) => setOverrideOutput(e.target.value)}
                  placeholder="Provide direct answer to replace workflow output..."
                  className="w-full rounded-lg border border-slate-400/20 bg-[#090B0F] px-3 py-2 text-xs text-[#F1F5F9] placeholder:text-[#64748B] focus:border-[#38BDF8]/60 focus:outline-none"
                />
              </div>
            ) : null}

            <div className="space-y-1">
              <label htmlFor="hitl-feedback-input" className="block text-xs font-medium text-[#CBD5E1]">
                Reviewer Feedback (optional)
              </label>
              <input
                id="hitl-feedback-input"
                type="text"
                value={feedback}
                onChange={(e) => setFeedback(e.target.value)}
                placeholder="Reason or guidance..."
                className="w-full rounded-lg border border-slate-400/20 bg-[#090B0F] px-3 py-1.5 text-xs text-[#F1F5F9] placeholder:text-[#64748B] focus:border-[#38BDF8]/60 focus:outline-none"
              />
            </div>

            {resumeError ? (
              <p role="alert" className="rounded-lg border border-[#EF4444]/30 bg-[#EF4444]/10 px-3 py-2 text-xs text-[#FCA5A5]">
                Resume failed (HTTP {resumeError.status || "ERR"}): {resumeError.detail}
              </p>
            ) : null}

            <Button type="submit" size="sm" disabled={resumeMutation.isPending}>
              {resumeMutation.isPending ? "Resuming Thread..." : "Submit Decision & Resume"}
            </Button>
          </form>
        </div>
      ) : null}
    </section>
  );
}
