"use client";

import { useState } from "react";
import { Check, CheckCircle2, Copy, Cpu, Wrench, XCircle } from "lucide-react";
import type { ApiCallTelemetry } from "@/lib/api/client";
import type { AgentRunResponse } from "@/lib/api/schemas";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";

interface SingleAgentPanelProps {
  result: { data: AgentRunResponse; telemetry: ApiCallTelemetry } | null;
}

function CopySnippet({ text, label }: { text: string; label: string }) {
  const [copied, setCopied] = useState(false);

  async function onCopy() {
    if (!navigator.clipboard) {
      return;
    }
    try {
      await navigator.clipboard.writeText(text);
      setCopied(true);
      setTimeout(() => setCopied(false), 1800);
    } catch {
      // Ignore clipboard denials
    }
  }

  return (
    <Button
      type="button"
      variant="ghost"
      size="sm"
      onClick={() => void onCopy()}
      aria-label={label}
      className="h-7 px-2 text-[11px]"
    >
      {copied ? (
        <>
          <Check className="h-3 w-3 text-[#22C55E]" /> Copied
        </>
      ) : (
        <>
          <Copy className="h-3 w-3" /> Copy
        </>
      )}
    </Button>
  );
}

export function SingleAgentPanel({ result }: SingleAgentPanelProps) {
  if (!result) {
    return (
      <section
        aria-label="Single-agent execution inspector"
        className="rounded-xl border border-slate-400/15 bg-[#0F131A]/90 p-5 sm:p-6 space-y-5"
      >
        <div className="flex items-start gap-3 border-b border-slate-400/15 pb-4">
          <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-lg border border-[#A78BFA]/30 bg-[#A78BFA]/10 text-[#C4B5FD]">
            <Cpu className="h-4 w-4" />
          </div>
          <div>
            <h3 className="text-sm font-semibold text-[#F1F5F9]">
              Direct Tool-Calling Agent Inspector
            </h3>
            <p className="mt-1 text-xs leading-relaxed text-[#94A3B8]">
              Dispatches <code className="font-mono-tabular text-[#CBD5E1]">POST /api/v1/agent/run</code>{" "}
              and inspects the synthesized response, active LLM model, execution timing, and exact
              ordered tool invocations.
            </p>
          </div>
        </div>

        <div className="grid gap-3 sm:grid-cols-2 text-xs">
          <div className="rounded-lg border border-slate-400/10 bg-[#161B24]/50 p-3.5 space-y-1">
            <span className="font-mono-tabular text-[11px] uppercase tracking-wider text-[#64748B]">
              Response Output
            </span>
            <p className="text-[#94A3B8]">
              Final answer text, model identifier, and server/client latency appear here once an
              agent run completes.
            </p>
          </div>
          <div className="rounded-lg border border-slate-400/10 bg-[#161B24]/50 p-3.5 space-y-1">
            <span className="font-mono-tabular text-[11px] uppercase tracking-wider text-[#64748B]">
              Tool Trace Scope
            </span>
            <p className="text-[#94A3B8]">
              Captures each <code className="font-mono-tabular">ToolCallSummary</code> returned by
              the backend with arguments, outputs/errors, and millisecond durations.
            </p>
          </div>
        </div>
      </section>
    );
  }

  const { data, telemetry } = result;
  const isOk = data.status.toLowerCase() === "completed";
  const correlationText = [
    `X-Execution-ID: ${telemetry.executionId ?? "—"}`,
    `X-Trace-ID: ${telemetry.traceId ?? "—"}`,
  ].join("\n");

  return (
    <section
      aria-label="Single-agent execution inspector"
      className="min-w-0 max-w-full rounded-xl border border-slate-400/15 bg-[#0F131A]/95 p-4 sm:p-5 space-y-5"
    >
      {/* Header summary */}
      <div className="flex flex-wrap items-start justify-between gap-3 border-b border-slate-400/15 pb-4">
        <div className="min-w-0 flex-1 space-y-1.5">
          <div className="flex flex-wrap items-center gap-2">
            <Badge variant={isOk ? "emerald" : "amber"}>{data.status}</Badge>
            <Badge variant="cyan" className="font-mono-tabular">
              model: {data.model}
            </Badge>
            <Badge variant="neutral" className="font-mono-tabular">
              {data.execution_time_seconds.toFixed(3)}s server
            </Badge>
            <Badge variant="neutral" className="font-mono-tabular">
              {telemetry.durationMs} ms RTT
            </Badge>
          </div>
          <p className="text-xs text-[#94A3B8] break-words">
            <span className="font-semibold text-[#CBD5E1]">Task: </span>
            {data.task}
          </p>
        </div>

        <CopySnippet text={JSON.stringify(data, null, 2)} label="Copy agent execution JSON" />
      </div>

      {/* Answer */}
      <div className="min-w-0 space-y-2">
        <div className="flex items-center justify-between gap-2">
          <h4 className="text-xs font-semibold uppercase tracking-wider text-[#94A3B8]">
            Agent Answer
          </h4>
          <CopySnippet text={data.answer} label="Copy agent answer" />
        </div>
        <div className="min-h-[112px] max-h-[380px] overflow-y-auto whitespace-pre-wrap break-words rounded-lg border border-slate-400/15 bg-[#090B0F] p-3.5 text-sm leading-relaxed text-[#F1F5F9]">
          {data.answer}
        </div>
      </div>

      {/* Tool Call Audit Trace */}
      <div className="min-w-0 space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2 text-xs font-semibold uppercase tracking-wider text-[#94A3B8]">
            <Wrench className="h-3.5 w-3.5 shrink-0 text-[#38BDF8]" />
            <span>Tool Call Audit Trace ({data.tool_calls.length})</span>
          </div>
        </div>

        {data.tool_calls.length > 0 ? (
          <ol className="max-h-[420px] space-y-3 overflow-y-auto pr-1">
            {data.tool_calls.map((call, idx) => (
              <li
                key={`${call.tool_name}-${idx}`}
                className="min-w-0 rounded-lg border border-slate-400/15 bg-[#161B24]/75 p-3.5 space-y-2.5"
              >
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex min-w-0 items-center gap-2">
                    <span className="shrink-0 rounded bg-[#090B0F] px-1.5 py-0.5 font-mono-tabular text-[10px] text-[#94A3B8]">
                      #{idx + 1}
                    </span>
                    <span className="truncate font-mono-tabular text-xs font-semibold text-[#F1F5F9]">
                      {call.tool_name}
                    </span>
                  </div>

                  <div className="flex items-center gap-2">
                    <Badge variant={call.success ? "emerald" : "crimson"}>
                      {call.success ? (
                        <CheckCircle2 className="h-3 w-3" />
                      ) : (
                        <XCircle className="h-3 w-3" />
                      )}
                      {call.success ? "Success" : "Failed"}
                    </Badge>
                    <Badge variant="neutral" className="font-mono-tabular">
                      {call.duration_ms.toFixed(2)} ms
                    </Badge>
                  </div>
                </div>

                <div className="grid min-w-0 gap-2 md:grid-cols-2">
                  <div className="min-w-0">
                    <span className="mb-1 block font-mono-tabular text-[10px] uppercase tracking-wider text-[#94A3B8]">
                      Arguments
                    </span>
                    <pre className="w-full max-w-full max-h-36 overflow-auto whitespace-pre-wrap [overflow-wrap:anywhere] rounded border border-slate-400/10 bg-[#090B0F] p-2 font-mono-tabular text-[11px] text-[#CBD5E1]">
                      {JSON.stringify(call.arguments, null, 2)}
                    </pre>
                  </div>

                  <div className="min-w-0">
                    <span className="mb-1 block font-mono-tabular text-[10px] uppercase tracking-wider text-[#94A3B8]">
                      {call.error ? "Error" : "Result"}
                    </span>
                    <pre
                      className={
                        call.error
                          ? "w-full max-w-full max-h-36 overflow-auto whitespace-pre-wrap [overflow-wrap:anywhere] rounded border border-[#EF4444]/30 bg-[#EF4444]/10 p-2 font-mono-tabular text-[11px] text-[#FCA5A5]"
                          : "w-full max-w-full max-h-36 overflow-auto whitespace-pre-wrap [overflow-wrap:anywhere] rounded border border-slate-400/10 bg-[#090B0F] p-2 font-mono-tabular text-[11px] text-[#CBD5E1]"
                      }
                    >
                      {call.error
                        ? call.error
                        : typeof call.result === "string"
                          ? call.result
                          : JSON.stringify(call.result ?? null, null, 2)}
                    </pre>
                  </div>
                </div>
              </li>
            ))}
          </ol>
        ) : (
          <p className="rounded-lg border border-slate-400/10 bg-[#161B24]/40 px-3 py-2.5 text-xs text-[#94A3B8]">
            No tools were invoked during this single-agent execution.
          </p>
        )}
      </div>

      {/* HTTP Correlation & Run Summary Footer */}
      <div className="grid min-w-0 gap-4 border-t border-slate-400/15 pt-4 text-xs sm:grid-cols-2">
        <div className="min-w-0 space-y-1.5">
          <div className="flex items-center justify-between gap-2">
            <span className="text-[11px] uppercase tracking-wider text-[#94A3B8]">
              HTTP Correlation Headers
            </span>
            <CopySnippet text={correlationText} label="Copy HTTP correlation headers" />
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
          <span className="block text-[11px] uppercase tracking-wider text-[#94A3B8]">
            Execution Summary
          </span>
          <div className="space-y-1 rounded-lg border border-slate-400/10 bg-[#090B0F] p-2.5 font-mono-tabular text-[11px]">
            <p className="text-[#CBD5E1]">
              Status: {data.status} · Model: {data.model}
            </p>
            <p className="text-[#94A3B8]">
              Server: {data.execution_time_seconds.toFixed(3)}s · RTT: {telemetry.durationMs} ms · Tool Calls:{" "}
              {data.tool_calls.length}
            </p>
          </div>
        </div>
      </div>
    </section>
  );
}
