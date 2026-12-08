"use client";

import { useEffect, useState } from "react";
import { motion } from "motion/react";
import { Cpu, GitBranch } from "lucide-react";
import { useAgentRun, useOrchestrationRun } from "@/lib/api/hooks";
import type { ApiCallTelemetry } from "@/lib/api/client";
import type { AgentRunResponse } from "@/lib/api/schemas";
import { useStudioStore } from "@/stores/studio-store";
import { cn } from "@/lib/utils";
import { ThreadContextBar } from "@/components/workspace/ThreadContextBar";
import { TaskComposer, type StudioExecutionMode } from "@/components/workspace/TaskComposer";
import { ExecutionGraph } from "@/components/workspace/ExecutionGraph";
import {
  ExecutionResultInspector,
  type NormalizedExecutionResult,
} from "@/components/workspace/ExecutionResultInspector";
import { SingleAgentPanel } from "@/components/workspace/SingleAgentPanel";
import { HitlPanel } from "@/components/workspace/HitlPanel";

export function OrchestrationStudio() {
  const [mode, setMode] = useState<StudioExecutionMode>("orchestration");
  const [elapsedSeconds, setElapsedSeconds] = useState(0);

  const [orchestrationResult, setOrchestrationResult] =
    useState<NormalizedExecutionResult | null>(null);
  const [agentResult, setAgentResult] = useState<{
    data: AgentRunResponse;
    telemetry: ApiCallTelemetry;
  } | null>(null);

  const activeThreadId = useStudioStore((s) => s.activeThreadId);
  const setActiveThreadId = useStudioStore((s) => s.setActiveThreadId);
  const upsertLocalThread = useStudioStore((s) => s.upsertLocalThread);

  const [hitlThreadId, setHitlThreadId] = useState("");

  const orchestrationMutation = useOrchestrationRun();
  const agentMutation = useAgentRun();

  const isRunning =
    mode === "orchestration" ? orchestrationMutation.isPending : agentMutation.isPending;

  useEffect(() => {
    if (!isRunning) {
      return;
    }
    const started = performance.now();
    const intervalId = window.setInterval(() => {
      setElapsedSeconds((performance.now() - started) / 1000);
    }, 100);
    return () => window.clearInterval(intervalId);
  }, [isRunning]);

  async function handleRunOrchestration(payload: {
    task: string;
    thread_id?: string | null;
    scope_id?: string;
    require_human_review?: boolean;
  }) {
    setElapsedSeconds(0);
    try {
      const response = await orchestrationMutation.mutateAsync(payload);
      setOrchestrationResult({
        kind: "orchestration",
        data: response.data,
        telemetry: response.telemetry,
      });

      const returnedThreadId = response.data.thread_id;
      if (returnedThreadId) {
        upsertLocalThread({
          threadId: returnedThreadId,
          scopeId: payload.scope_id || "default",
          lastTask: response.data.task,
          lastStatus: response.data.status,
          source: "orchestration_response",
          updatedAt: new Date().toISOString(),
        });
        if (
          response.data.status.toLowerCase() === "interrupted" ||
          Boolean(response.data.pending_approval)
        ) {
          setHitlThreadId(returnedThreadId);
        } else if (!hitlThreadId) {
          setHitlThreadId(returnedThreadId);
        }
      }
    } catch {
      // Error surfaced in TaskComposer via orchestrationMutation.error
    }
  }

  async function handleRunAgent(payload: { task: string }) {
    setElapsedSeconds(0);
    try {
      const response = await agentMutation.mutateAsync(payload);
      setAgentResult(response);
    } catch {
      // Error surfaced in TaskComposer via agentMutation.error
    }
  }

  function handleHitlResumed(resumed: NormalizedExecutionResult) {
    setOrchestrationResult(resumed);
    if (resumed.data.thread_id) {
      upsertLocalThread({
        threadId: resumed.data.thread_id,
        scopeId: "default",
        lastTask: "HITL resumed workflow",
        lastStatus: resumed.data.status,
        source: "hitl_resume",
        updatedAt: new Date().toISOString(),
      });
    }
  }

  return (
    <motion.div
      initial={{ opacity: 0, y: 4 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ duration: 0.16 }}
      className="space-y-4"
    >
      {/* Mode Switcher Bar */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div
          role="tablist"
          aria-label="Orchestration studio execution mode"
          className="grid w-full grid-cols-2 rounded-xl border border-slate-400/15 bg-[#0F131A] p-1 sm:inline-flex sm:w-auto"
        >
          <button
            type="button"
            role="tab"
            id="tab-orchestration"
            aria-label="Multi-Agent Orchestration"
            aria-selected={mode === "orchestration"}
            aria-controls="panel-orchestration"
            onClick={() => setMode("orchestration")}
            className={cn(
              "inline-flex items-center justify-center gap-1.5 rounded-lg px-2.5 py-2 text-[11px] font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#38BDF8]/60 sm:gap-2 sm:px-3.5 sm:py-1.5 sm:text-xs",
              mode === "orchestration"
                ? "bg-[#161B24] text-[#F1F5F9] ring-1 ring-[#38BDF8]/35"
                : "text-[#94A3B8] hover:text-[#F1F5F9]",
            )}
          >
            <GitBranch className="h-3.5 w-3.5 shrink-0 text-[#38BDF8]" />
            <span className="truncate">
              Multi-Agent<span className="sr-only sm:not-sr-only"> Orchestration</span>
            </span>
          </button>

          <button
            type="button"
            role="tab"
            id="tab-agent"
            aria-label="Single-Agent Tool Run"
            aria-selected={mode === "agent"}
            aria-controls="panel-agent"
            onClick={() => setMode("agent")}
            className={cn(
              "inline-flex items-center justify-center gap-1.5 rounded-lg px-2.5 py-2 text-[11px] font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#38BDF8]/60 sm:gap-2 sm:px-3.5 sm:py-1.5 sm:text-xs",
              mode === "agent"
                ? "bg-[#161B24] text-[#F1F5F9] ring-1 ring-[#A78BFA]/35"
                : "text-[#94A3B8] hover:text-[#F1F5F9]",
            )}
          >
            <Cpu className="h-3.5 w-3.5 shrink-0 text-[#A78BFA]" />
            <span className="truncate">
              Single-Agent<span className="sr-only sm:not-sr-only"> Tool Run</span>
            </span>
          </button>
        </div>
      </div>

      {/* Local browser-session thread context switcher (shown in orchestration mode) */}
      {mode === "orchestration" ? (
        <ThreadContextBar
          onSelectThread={(threadId) => {
            if (threadId) {
              setHitlThreadId(threadId);
            }
          }}
        />
      ) : null}

      {/* Main Responsive Split Studio Layout */}
      <div
        role="tabpanel"
        id={mode === "orchestration" ? "panel-orchestration" : "panel-agent"}
        aria-labelledby={mode === "orchestration" ? "tab-orchestration" : "tab-agent"}
        className="grid grid-cols-1 gap-5 xl:grid-cols-[minmax(360px,38%)_minmax(0,1fr)] items-start"
      >
        {/* Left Column: Composer & HITL Controls */}
        <div className="min-w-0 w-full space-y-5">
          <TaskComposer
            mode={mode}
            activeThreadId={activeThreadId}
            onChangeThreadId={setActiveThreadId}
            isRunning={isRunning}
            elapsedSeconds={elapsedSeconds}
            error={
              mode === "orchestration" ? orchestrationMutation.error : agentMutation.error
            }
            onRunOrchestration={handleRunOrchestration}
            onRunAgent={handleRunAgent}
          />

          {mode === "orchestration" ? (
            <HitlPanel
              inspectedThreadId={hitlThreadId}
              onSelectThreadToInspect={(threadId) => {
                setHitlThreadId(threadId);
                setActiveThreadId(threadId);
              }}
              onResumed={handleHitlResumed}
            />
          ) : null}
        </div>

        {/* Right Column: Execution Graph + Result Inspector OR Single-Agent Tool Audit */}
        <div className="min-w-0 w-full space-y-5">
          {mode === "orchestration" ? (
            <>
              <ExecutionGraph
                agentsUsed={orchestrationResult?.data.agents_used ?? []}
                status={orchestrationResult?.data.status ?? null}
                pendingApproval={orchestrationResult?.data.pending_approval ?? null}
                isRunning={orchestrationMutation.isPending}
                elapsedSeconds={elapsedSeconds}
                hasRun={Boolean(orchestrationResult)}
              />

              <ExecutionResultInspector
                result={orchestrationResult}
                onInspectHitlThread={(threadId) => setHitlThreadId(threadId)}
              />
            </>
          ) : (
            <SingleAgentPanel result={agentResult} />
          )}
        </div>
      </div>
    </motion.div>
  );
}
