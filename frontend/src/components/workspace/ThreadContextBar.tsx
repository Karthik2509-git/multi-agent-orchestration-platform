"use client";

import { useState, type FormEvent } from "react";
import { GitCommitHorizontal, Info, Plus, Trash2 } from "lucide-react";
import { useStudioStore } from "@/stores/studio-store";
import { formatTimestampTime } from "@/lib/utils";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";

interface ThreadContextBarProps {
  onSelectThread?: (threadId: string) => void;
}

export function ThreadContextBar({ onSelectThread }: ThreadContextBarProps) {
  const activeThreadId = useStudioStore((s) => s.activeThreadId);
  const setActiveThreadId = useStudioStore((s) => s.setActiveThreadId);
  const localThreads = useStudioStore((s) => s.localThreads);
  const upsertLocalThread = useStudioStore((s) => s.upsertLocalThread);
  const clearLocalThreads = useStudioStore((s) => s.clearLocalThreads);

  const [manualThreadInput, setManualThreadInput] = useState("");

  function handleAttachManualThread(e: FormEvent) {
    e.preventDefault();
    const trimmed = manualThreadInput.trim();
    if (!trimmed) {
      return;
    }
    upsertLocalThread({
      threadId: trimmed,
      scopeId: "default",
      lastTask: "Manually attached thread ID (state fetched per endpoint)",
      lastStatus: "manual",
      source: "manual_entry",
      updatedAt: new Date().toISOString(),
    });
    onSelectThread?.(trimmed);
    setManualThreadInput("");
  }

  function handleNewUuidThread() {
    const newId =
      typeof crypto !== "undefined" && typeof crypto.randomUUID === "function"
        ? crypto.randomUUID()
        : `thread-${Date.now()}`;
    upsertLocalThread({
      threadId: newId,
      scopeId: "default",
      lastTask: "Initialized locally (not yet submitted to backend)",
      lastStatus: "local_draft",
      source: "manual_entry",
      updatedAt: new Date().toISOString(),
    });
    onSelectThread?.(newId);
  }

  return (
    <section
      aria-label="Local browser thread context switcher"
      className="rounded-xl border border-slate-400/15 bg-[#0F131A]/90 px-3.5 py-2.5 sm:px-4 sm:py-3 space-y-2"
    >
      <div className="flex flex-col gap-2.5 sm:flex-row sm:flex-wrap sm:items-center sm:justify-between sm:gap-3">
        <div className="flex min-w-0 flex-wrap items-center gap-2">
          <GitCommitHorizontal className="h-4 w-4 shrink-0 text-[#38BDF8]" />
          <span className="text-xs font-semibold text-[#F1F5F9]">Active Thread Context</span>
          <Badge variant="neutral" className="font-mono-tabular">
            Local Browser History Only
          </Badge>
          {activeThreadId ? (
            <code className="max-w-full sm:max-w-[260px] truncate rounded border border-[#38BDF8]/25 bg-[#090B0F] px-2 py-0.5 font-mono-tabular text-[11px] text-[#7DD3FC]">
              {activeThreadId}
            </code>
          ) : (
            <span className="font-mono-tabular text-[11px] text-[#94A3B8]">
              Auto-assign UUID on run
            </span>
          )}
        </div>

        <div className="flex w-full flex-col gap-2 sm:w-auto sm:flex-row sm:flex-wrap sm:items-center">
          <form
            onSubmit={handleAttachManualThread}
            className="flex w-full min-w-0 items-center gap-2 sm:w-auto sm:flex-initial"
          >
            <label htmlFor="attach-thread-input" className="sr-only">
              Attach known thread ID
            </label>
            <input
              id="attach-thread-input"
              type="text"
              value={manualThreadInput}
              onChange={(e) => setManualThreadInput(e.target.value)}
              placeholder="Attach existing thread_id..."
              className="h-8 min-w-0 flex-1 rounded-md border border-slate-400/20 bg-[#090B0F] px-2.5 font-mono-tabular text-xs text-[#F1F5F9] placeholder:text-[#64748B] focus:border-[#38BDF8]/60 focus:outline-none sm:h-7 sm:w-52 sm:text-[11px]"
            />
            <Button
              type="submit"
              variant="secondary"
              size="sm"
              className="h-8 shrink-0 px-3 text-xs sm:h-7 sm:px-2.5 sm:text-[11px]"
            >
              Attach
            </Button>
          </form>

          <div className="flex flex-wrap items-center gap-2">
            <Button
              type="button"
              variant="secondary"
              size="sm"
              onClick={handleNewUuidThread}
              className="h-8 px-2.5 text-xs sm:h-7 sm:text-[11px]"
            >
              <Plus className="h-3 w-3" />
              New Thread
            </Button>

            {activeThreadId ? (
              <Button
                type="button"
                variant="ghost"
                size="sm"
                onClick={() => {
                  setActiveThreadId("");
                  onSelectThread?.("");
                }}
                className="h-8 px-2.5 text-xs sm:h-7 sm:px-2 sm:text-[11px]"
              >
                Auto
              </Button>
            ) : null}

            {localThreads.length > 0 ? (
              <Button
                type="button"
                variant="ghost"
                size="sm"
                onClick={clearLocalThreads}
                aria-label="Clear local session thread list"
                className="h-8 px-2.5 text-xs text-[#94A3B8] hover:text-[#FCA5A5] sm:h-7 sm:px-2 sm:text-[11px]"
              >
                <Trash2 className="h-3.5 w-3.5 sm:h-3 sm:w-3" />
              </Button>
            ) : null}
          </div>
        </div>
      </div>

      {/* Local threads pill list + explicit backend persistence clarification */}
      <div className="flex flex-wrap items-center justify-between gap-2 text-[11px]">
        {localThreads.length > 0 ? (
          <div className="w-full space-y-1.5">
            <div className="flex flex-wrap items-center gap-1.5" role="group" aria-label="Switch local session thread">
              {localThreads.map((item) => {
                const isSelected = item.threadId === activeThreadId;
                return (
                  <button
                    key={item.threadId}
                    type="button"
                    onClick={() => {
                      setActiveThreadId(item.threadId);
                      onSelectThread?.(item.threadId);
                    }}
                    title={`${item.lastTask} (${formatTimestampTime(item.updatedAt)})`}
                    className={
                      isSelected
                        ? "inline-flex items-center gap-1.5 rounded-md border border-[#38BDF8]/50 bg-[#38BDF8]/15 px-2 py-0.5 font-mono-tabular text-[11px] text-[#F1F5F9] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#38BDF8]/60"
                        : "inline-flex items-center gap-1.5 rounded-md border border-slate-400/15 bg-[#161B24] px-2 py-0.5 font-mono-tabular text-[11px] text-[#94A3B8] hover:text-[#F1F5F9] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#38BDF8]/60"
                    }
                  >
                    <span>{item.threadId.slice(0, 12)}</span>
                    <span className="text-[10px] text-[#94A3B8]">{item.lastStatus}</span>
                  </button>
                );
              })}
            </div>
            <p className="text-[10px] text-[#94A3B8]">
              Session pills above reflect threads run or attached in this browser only; server checkpoints are queried per exact{" "}
              <code className="font-mono-tabular text-[#CBD5E1]">thread_id</code>.
            </p>
          </div>
        ) : (
          <div className="flex items-start gap-2 text-[11px] text-[#94A3B8]">
            <Info className="mt-0.5 h-3.5 w-3.5 shrink-0" />
            <p className="min-w-0 leading-relaxed">
              FastAPI stores checkpoints server-side by exact{" "}
              <code className="font-mono-tabular text-[#CBD5E1]">thread_id</code>; the API
              provides no server thread-list endpoint. Threads run here appear in local memory.
            </p>
          </div>
        )}
      </div>
    </section>
  );
}
