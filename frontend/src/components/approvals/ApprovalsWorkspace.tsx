"use client";

import { useState, type FormEvent } from "react";
import { motion } from "motion/react";
import {
  CheckCircle2,
  Clock,
  Info,
  PauseCircle,
  RefreshCw,
  ShieldCheck,
} from "lucide-react";
import { ApiClientError } from "@/lib/api/client";
import { usePendingApproval, useResumeHitlTask } from "@/lib/api/hooks";
import type { ApprovalDecision, ResumeTaskRequest } from "@/lib/api/schemas";
import { useStudioStore } from "@/stores/studio-store";
import { formatTimestampTime } from "@/lib/utils";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { CopyButton } from "@/components/ui/copy-button";
import { ConfirmDialog } from "@/components/ui/confirm-dialog";
import {
  ExecutionResultInspector,
  type NormalizedExecutionResult,
} from "@/components/workspace/ExecutionResultInspector";
import { AdminReplayPanel } from "@/components/approvals/AdminReplayPanel";

const CONSEQUENTIAL_DECISIONS = new Set<ApprovalDecision>(["reject", "modify", "take_over"]);

export function ApprovalsWorkspace() {
  const activeThreadId = useStudioStore((s) => s.activeThreadId);
  const localThreads = useStudioStore((s) => s.localThreads);
  const upsertLocalThread = useStudioStore((s) => s.upsertLocalThread);

  const [inspectedThreadId, setInspectedThreadId] = useState(activeThreadId);
  const [threadInput, setThreadInput] = useState(activeThreadId);
  const [decision, setDecision] = useState<ApprovalDecision>("approve");
  const [feedback, setFeedback] = useState("");
  const [modifiedActionJson, setModifiedActionJson] = useState("{}");
  const [overrideOutput, setOverrideOutput] = useState("");
  const [validationError, setValidationError] = useState<string | null>(null);
  const [confirmPayload, setConfirmPayload] = useState<ResumeTaskRequest | null>(null);
  const [resumeResult, setResumeResult] = useState<NormalizedExecutionResult | null>(null);

  const pendingQuery = usePendingApproval(inspectedThreadId);
  const resumeMutation = useResumeHitlTask();

  function selectThread(threadId: string) {
    const trimmed = threadId.trim();
    setValidationError(null);
    setThreadInput(trimmed);
    setInspectedThreadId(trimmed);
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
      return;
    }
    setInspectedThreadId(trimmed);
  }

  function buildValidatedResumePayload(): ResumeTaskRequest | null {
    setValidationError(null);
    const targetThread = inspectedThreadId.trim();
    if (!targetThread) {
      setValidationError("Inspect or select a target thread_id before submitting a decision.");
      return null;
    }

    let parsedModifiedAction: Record<string, unknown> | undefined;
    if (decision === "modify") {
      try {
        const parsed = JSON.parse(modifiedActionJson);
        if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) {
          setValidationError("Modified action parameters must be a JSON object.");
          return null;
        }
        parsedModifiedAction = parsed as Record<string, unknown>;
      } catch {
        setValidationError("Modified action parameters must be valid JSON.");
        return null;
      }
    }

    if (decision === "take_over" && !overrideOutput.trim()) {
      setValidationError("Provide an override output when choosing take_over.");
      return null;
    }

    const activeRequest = pendingQuery.data?.data.request;
    return {
      decision,
      feedback: feedback.trim() || undefined,
      modified_action: parsedModifiedAction,
      override_output: decision === "take_over" ? overrideOutput.trim() : undefined,
      interrupt_id: activeRequest?.interrupt_id,
    };
  }

  async function dispatchResume(payload: ResumeTaskRequest) {
    const targetThread = inspectedThreadId.trim();
    try {
      const res = await resumeMutation.mutateAsync({ threadId: targetThread, payload });
      setConfirmPayload(null);
      setFeedback("");
      setOverrideOutput("");
      setResumeResult({ kind: "resume", data: res.data, telemetry: res.telemetry });
      upsertLocalThread({
        threadId: res.data.thread_id,
        scopeId: "default",
        lastTask: `HITL ${payload.decision} resume`,
        lastStatus: res.data.status,
        source: "hitl_resume",
        updatedAt: new Date().toISOString(),
      });
    } catch {
      setConfirmPayload(null);
    }
  }

  function handleDecisionFormSubmit(e: FormEvent) {
    e.preventDefault();
    const payload = buildValidatedResumePayload();
    if (!payload) {
      return;
    }
    if (CONSEQUENTIAL_DECISIONS.has(payload.decision)) {
      setConfirmPayload(payload);
      return;
    }
    void dispatchResume(payload);
  }

  const pendingData = pendingQuery.data?.data;
  const activeRequest = pendingData?.has_pending_approval ? pendingData.request : null;
  const queryError = pendingQuery.error instanceof ApiClientError ? pendingQuery.error : null;
  const resumeError = resumeMutation.error instanceof ApiClientError ? resumeMutation.error : null;

  return (
    <motion.div
      initial={{ opacity: 0, y: 4 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ duration: 0.16 }}
      className="space-y-5"
    >
      {/* Header + Honest Backend Limitation Disclosure */}
      <section className="rounded-xl border border-slate-400/15 bg-[#0F131A]/90 p-4 sm:p-5 space-y-3">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div className="space-y-1">
            <div className="flex flex-wrap items-center gap-2">
              <ShieldCheck className="h-4 w-4 text-[#F59E0B]" />
              <h1 className="text-base font-semibold text-[#F1F5F9] sm:text-lg">
                Human-in-the-Loop Governance &amp; Execution Replay
              </h1>
              <Badge variant="neutral" className="font-mono-tabular">
                Exact Thread Inspection Only
              </Badge>
            </div>
            <p className="text-xs leading-relaxed text-[#94A3B8]">
              Inspect interrupted LangGraph threads by known <code className="font-mono-tabular text-[#CBD5E1]">thread_id</code>,
              submit review decisions (<code className="font-mono-tabular">approve</code>,{" "}
              <code className="font-mono-tabular">reject</code>,{" "}
              <code className="font-mono-tabular">modify</code>,{" "}
              <code className="font-mono-tabular">take_over</code>), or trigger an Admin-only
              execution fork.
            </p>
          </div>
        </div>

        <div className="flex items-start gap-2 rounded-lg border border-slate-400/15 bg-[#161B24]/50 px-3 py-2 text-[11px] text-[#94A3B8]">
          <Info className="mt-0.5 h-3.5 w-3.5 shrink-0 text-[#38BDF8]" />
          <p className="leading-relaxed">
            The FastAPI backend does not expose a global pending approval queue or server thread
            directory. Thread pills below are sourced strictly from your current browser-session
            history.
          </p>
        </div>

        {/* Known Thread Search & Local Session Switcher */}
        <form onSubmit={handleInspectSubmit} className="flex flex-col gap-2 sm:flex-row">
          <label htmlFor="approvals-thread-input" className="sr-only">
            Known thread ID to inspect
          </label>
          <input
            id="approvals-thread-input"
            type="text"
            value={threadInput}
            onChange={(e) => setThreadInput(e.target.value)}
            placeholder="Enter known thread_id (e.g. from paused orchestration run)..."
            className="h-9 min-w-0 flex-1 rounded-lg border border-slate-400/20 bg-[#090B0F] px-3 font-mono-tabular text-xs text-[#F1F5F9] placeholder:text-[#64748B] focus:border-[#38BDF8]/60 focus:outline-none"
          />
          <div className="flex items-center gap-2">
            <Button
              type="submit"
              disabled={pendingQuery.isFetching}
              className="h-9 shrink-0"
            >
              Inspect Thread
            </Button>
            {inspectedThreadId ? (
              <Button
                type="button"
                variant="secondary"
                disabled={pendingQuery.isFetching}
                onClick={() => void pendingQuery.refetch()}
                aria-label="Refresh pending approval state"
                className="h-9 shrink-0"
              >
                <RefreshCw
                  className={
                    pendingQuery.isFetching
                      ? "h-3.5 w-3.5 animate-spin motion-reduce:animate-none"
                      : "h-3.5 w-3.5"
                  }
                />
                Re-check
              </Button>
            ) : null}
          </div>
        </form>

        {localThreads.length > 0 ? (
          <div className="space-y-1.5 pt-1">
            <span className="block text-[11px] font-medium text-[#94A3B8]">
              Local Browser Session Threads ({localThreads.length})
            </span>
            <div className="flex flex-wrap gap-1.5" role="group" aria-label="Browser session thread shortcuts">
              {localThreads.map((entry) => {
                const selected = entry.threadId === inspectedThreadId;
                return (
                  <button
                    key={entry.threadId}
                    type="button"
                    onClick={() => selectThread(entry.threadId)}
                    title={`${entry.threadId} — ${entry.lastTask} (${formatTimestampTime(entry.updatedAt)})`}
                    className={
                      selected
                        ? "inline-flex items-center gap-1.5 rounded-md border border-[#38BDF8]/50 bg-[#38BDF8]/15 px-2.5 py-1 font-mono-tabular text-[11px] text-[#F1F5F9]"
                        : "inline-flex items-center gap-1.5 rounded-md border border-slate-400/15 bg-[#161B24] px-2.5 py-1 font-mono-tabular text-[11px] text-[#94A3B8] hover:text-[#F1F5F9]"
                    }
                  >
                    <span>{entry.threadId.slice(0, 12)}</span>
                    <span className="text-[10px] text-[#64748B]">{entry.lastStatus}</span>
                  </button>
                );
              })}
            </div>
          </div>
        ) : null}
      </section>

      {/* Main Split Grid */}
      <div className="grid gap-5 xl:grid-cols-12 xl:items-start">
        {/* Left Column: Pending Gate Inspection & Decision Controls */}
        <div className="min-w-0 space-y-5 xl:col-span-6">
          <section
            aria-label="Pending approval details and decision controls"
            className="min-w-0 rounded-xl border border-slate-400/15 bg-[#0F131A]/95 p-4 sm:p-5 space-y-4"
          >
            <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-400/15 pb-3">
              <div className="min-w-0">
                <h2 className="text-sm font-semibold text-[#F1F5F9]">Pending Approval Inspector</h2>
                <p className="font-mono-tabular text-[11px] text-[#64748B]">
                  GET /api/v1/hitl/pending/&#123;thread_id&#125;
                </p>
              </div>
              {inspectedThreadId ? (
                <CopyButton value={inspectedThreadId} label="Copy inspected thread ID" />
              ) : null}
            </div>

            {validationError ? (
              <p
                role="alert"
                className="rounded-lg border border-[#EF4444]/35 bg-[#EF4444]/10 px-3 py-2 text-xs text-[#FCA5A5]"
              >
                {validationError}
              </p>
            ) : null}

            {queryError ? (
              <div
                role="alert"
                className="rounded-lg border border-[#EF4444]/35 bg-[#EF4444]/10 px-3 py-2.5 text-xs text-[#FCA5A5] break-words"
              >
                Inspection failed (HTTP {queryError.status || "ERR"}): {queryError.detail}
              </div>
            ) : null}

            {!inspectedThreadId ? (
              <div className="rounded-lg border border-dashed border-slate-400/20 bg-[#161B24]/40 p-5 text-center space-y-1.5">
                <Clock className="mx-auto h-5 w-5 text-[#64748B]" />
                <p className="text-xs font-medium text-[#CBD5E1]">No Thread ID Selected</p>
                <p className="text-[11px] text-[#94A3B8]">
                  Enter a known <code className="font-mono-tabular">thread_id</code> above or select
                  a session thread from a recent orchestration run.
                </p>
              </div>
            ) : pendingQuery.isLoading ? (
              <p className="text-xs text-[#94A3B8]">
                Querying LangGraph checkpoint for thread{" "}
                <code className="break-all font-mono-tabular text-[#CBD5E1]">
                  {inspectedThreadId}
                </code>
                ...
              </p>
            ) : pendingData && !pendingData.has_pending_approval ? (
              <div className="flex items-start gap-2.5 rounded-lg border border-[#22C55E]/25 bg-[#22C55E]/10 p-3.5 text-xs text-[#86EFAC]">
                <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0" />
                <div className="min-w-0 space-y-1">
                  <p className="font-medium">No Pending Approval</p>
                  <p className="break-words text-[#CBD5E1]">
                    Thread <code className="break-all font-mono-tabular">{pendingData.thread_id}</code>{" "}
                    is not paused at an HITL interrupt gate.
                  </p>
                </div>
              </div>
            ) : activeRequest ? (
              <div className="space-y-4">
                {/* Pending HITL Request Card */}
                <div className="rounded-lg border border-[#F59E0B]/35 bg-[#F59E0B]/5 p-3.5 space-y-3">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <span className="flex items-center gap-1.5 text-xs font-semibold text-[#FBBF24]">
                      <PauseCircle className="h-4 w-4 shrink-0" />
                      Approval Required
                    </span>
                    <div className="flex flex-wrap items-center gap-1.5">
                      <Badge variant="amber" className="font-mono-tabular">
                        {activeRequest.level}
                      </Badge>
                      <Badge variant="neutral" className="font-mono-tabular">
                        {activeRequest.action_type}
                      </Badge>
                    </div>
                  </div>

                  <div className="space-y-1.5 text-xs">
                    <p className="font-medium text-[#F1F5F9] break-words">{activeRequest.reason}</p>
                    {activeRequest.context_summary ? (
                      <p className="text-[#CBD5E1] break-words">{activeRequest.context_summary}</p>
                    ) : null}
                  </div>

                  <dl className="grid gap-2 rounded-md border border-slate-400/15 bg-[#090B0F] p-2.5 text-[11px] sm:grid-cols-2">
                    <div className="min-w-0">
                      <dt className="text-[#64748B] uppercase tracking-wider text-[10px]">
                        Interrupt ID
                      </dt>
                      <dd className="break-all font-mono-tabular text-[#CBD5E1]">
                        {activeRequest.interrupt_id}
                      </dd>
                    </div>
                    <div className="min-w-0">
                      <dt className="text-[#64748B] uppercase tracking-wider text-[10px]">
                        Created At
                      </dt>
                      <dd className="font-mono-tabular text-[#CBD5E1]">
                        {activeRequest.created_at}
                      </dd>
                    </div>
                  </dl>

                  <div className="space-y-1">
                    <div className="flex items-center justify-between gap-2">
                      <span className="text-[10px] font-semibold uppercase tracking-wider text-[#94A3B8]">
                        Action Details Payload
                      </span>
                      <CopyButton
                        value={JSON.stringify(activeRequest.action_details, null, 2)}
                        label="Copy action details JSON"
                        compact
                      />
                    </div>
                    <pre className="max-h-48 w-full overflow-auto whitespace-pre-wrap [overflow-wrap:anywhere] rounded-md border border-slate-400/15 bg-[#090B0F] p-2.5 font-mono-tabular text-[11px] text-[#FDE68A]">
                      {JSON.stringify(activeRequest.action_details, null, 2)}
                    </pre>
                  </div>
                </div>

                {/* Review Decision Form */}
                <form
                  onSubmit={handleDecisionFormSubmit}
                  className="space-y-3.5 border-t border-slate-400/15 pt-4"
                >
                  <div className="space-y-1.5">
                    <label
                      htmlFor="approvals-decision-select"
                      className="block text-xs font-medium text-[#CBD5E1]"
                    >
                      Reviewer Decision
                    </label>
                    <select
                      id="approvals-decision-select"
                      value={decision}
                      onChange={(e) => setDecision(e.target.value as ApprovalDecision)}
                      className="w-full rounded-lg border border-slate-400/20 bg-[#090B0F] px-3 py-2 text-xs text-[#F1F5F9] focus:border-[#38BDF8]/60 focus:outline-none"
                    >
                      {activeRequest.available_decisions.map((opt) => (
                        <option key={opt} value={opt}>
                          {opt}
                        </option>
                      ))}
                    </select>
                  </div>

                  {decision === "modify" ? (
                    <div className="space-y-1.5">
                      <label
                        htmlFor="approvals-modified-json"
                        className="block text-xs font-medium text-[#CBD5E1]"
                      >
                        Modified Action Parameters (JSON Object)
                      </label>
                      <textarea
                        id="approvals-modified-json"
                        rows={4}
                        value={modifiedActionJson}
                        onChange={(e) => setModifiedActionJson(e.target.value)}
                        className="w-full rounded-lg border border-slate-400/20 bg-[#090B0F] px-3 py-2 font-mono-tabular text-xs text-[#F1F5F9] focus:border-[#38BDF8]/60 focus:outline-none"
                      />
                    </div>
                  ) : null}

                  {decision === "take_over" ? (
                    <div className="space-y-1.5">
                      <label
                        htmlFor="approvals-override-output"
                        className="block text-xs font-medium text-[#CBD5E1]"
                      >
                        Take-Over Replacement Output (requires `hitl:takeover` permission)
                      </label>
                      <textarea
                        id="approvals-override-output"
                        rows={3}
                        value={overrideOutput}
                        onChange={(e) => setOverrideOutput(e.target.value)}
                        placeholder="Provide direct final answer replacing remaining workflow steps..."
                        className="w-full rounded-lg border border-slate-400/20 bg-[#090B0F] px-3 py-2 text-xs text-[#F1F5F9] placeholder:text-[#64748B] focus:border-[#38BDF8]/60 focus:outline-none"
                      />
                    </div>
                  ) : null}

                  <div className="space-y-1.5">
                    <label
                      htmlFor="approvals-feedback-input"
                      className="block text-xs font-medium text-[#CBD5E1]"
                    >
                      Reviewer Feedback (optional)
                    </label>
                    <input
                      id="approvals-feedback-input"
                      type="text"
                      value={feedback}
                      onChange={(e) => setFeedback(e.target.value)}
                      placeholder="Audit reason or instructions for checkpoint trace..."
                      className="w-full rounded-lg border border-slate-400/20 bg-[#090B0F] px-3 py-2 text-xs text-[#F1F5F9] placeholder:text-[#64748B] focus:border-[#38BDF8]/60 focus:outline-none"
                    />
                  </div>

                  {resumeError ? (
                    <p
                      role="alert"
                      className="rounded-lg border border-[#EF4444]/35 bg-[#EF4444]/10 px-3 py-2 text-xs text-[#FCA5A5] break-words"
                    >
                      Resume failed (HTTP {resumeError.status || "ERR"}): {resumeError.detail}
                    </p>
                  ) : null}

                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <span className="text-[11px] text-[#64748B]">
                      {CONSEQUENTIAL_DECISIONS.has(decision)
                        ? "Confirmation required before dispatch."
                        : "Dispatches immediately to POST /api/v1/hitl/resume/{thread_id}."}
                    </span>
                    <Button
                      type="submit"
                      variant={decision === "reject" ? "destructive" : "default"}
                      disabled={resumeMutation.isPending}
                    >
                      {resumeMutation.isPending
                        ? "Resuming Thread..."
                        : CONSEQUENTIAL_DECISIONS.has(decision)
                          ? `Review & Submit (${decision})`
                          : "Approve & Resume"}
                    </Button>
                  </div>
                </form>
              </div>
            ) : null}
          </section>

          {resumeResult ? (
            <ExecutionResultInspector
              result={resumeResult}
              onInspectHitlThread={(id) => selectThread(id)}
            />
          ) : null}
        </div>

        {/* Right Column: Admin Execution Fork / Replay */}
        <div className="min-w-0 xl:col-span-6">
          <AdminReplayPanel
            suggestedThreadId={inspectedThreadId}
            onSelectThread={(id) => selectThread(id)}
          />
        </div>
      </div>

      {/* Confirmation dialog for reject / modify / take_over */}
      <ConfirmDialog
        open={confirmPayload !== null}
        onOpenChange={(open) => {
          if (!open) {
            setConfirmPayload(null);
          }
        }}
        title={`Confirm HITL '${confirmPayload?.decision ?? ""}' Decision`}
        description="This action mutates the paused LangGraph checkpoint execution state and cannot be undone."
        detail={
          confirmPayload
            ? `thread_id: ${inspectedThreadId}\ndecision: ${confirmPayload.decision}${
                confirmPayload.feedback ? `\nfeedback: ${confirmPayload.feedback}` : ""
              }`
            : undefined
        }
        confirmLabel={`Confirm ${confirmPayload?.decision ?? ""}`}
        confirmVariant={confirmPayload?.decision === "reject" ? "destructive" : "default"}
        isPending={resumeMutation.isPending}
        onConfirm={() => {
          if (confirmPayload) {
            return dispatchResume(confirmPayload);
          }
        }}
      />
    </motion.div>
  );
}
