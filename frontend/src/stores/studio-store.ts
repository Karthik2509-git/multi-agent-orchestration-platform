import { create } from "zustand";

/** Live rate-limit metadata extracted from FastAPI X-RateLimit-* and Retry-After headers. */
export interface RateLimitSnapshot {
  limit: number | null;
  remaining: number | null;
  resetEpochSeconds: number | null;
  retryAfterSeconds: number | null;
  updatedAt: string;
}

/** Real non-sensitive HTTP telemetry record captured by the browser API client. */
export interface CapturedHttpTrace {
  id: string;
  method: string;
  path: string;
  status: number;
  ok?: boolean;
  durationMs: number;
  executionId: string | null;
  traceId: string | null;
  rateLimitRemaining: number | null;
  rateLimitLimit: number | null;
  rateLimitReset?: number | null;
  retryAfterSeconds?: number | null;
  timestamp: string;
  startedAt?: string;
  completedAt?: string;
  requestSummary?: string | null;
  responseContentType?: string | null;
  errorMessage?: string;
}

/**
 * Local browser-session thread convenience record.
 * Distinct from server-side checkpoint persistence: FastAPI does not expose a thread listing endpoint.
 */
export interface LocalThreadContextEntry {
  threadId: string;
  scopeId: string;
  lastTask: string;
  lastStatus: string;
  source: "orchestration_response" | "hitl_resume" | "manual_entry";
  updatedAt: string;
}

interface StudioState {
  sidebarCollapsed: boolean;
  setSidebarCollapsed: (collapsed: boolean) => void;
  toggleSidebar: () => void;
  sessionDialogOpen: boolean;
  setSessionDialogOpen: (open: boolean) => void;
  rateLimit: RateLimitSnapshot | null;
  updateRateLimit: (snapshot: RateLimitSnapshot) => void;
  traces: CapturedHttpTrace[];
  recordTrace: (trace: CapturedHttpTrace) => void;
  clearTraces: () => void;
  activeThreadId: string;
  setActiveThreadId: (threadId: string) => void;
  localThreads: LocalThreadContextEntry[];
  upsertLocalThread: (entry: LocalThreadContextEntry) => void;
  clearLocalThreads: () => void;
}

const MAX_TRACES = 100;
const MAX_LOCAL_THREADS = 25;

export const useStudioStore = create<StudioState>((set) => ({
  sidebarCollapsed: false,
  setSidebarCollapsed: (collapsed) => set({ sidebarCollapsed: collapsed }),
  toggleSidebar: () => set((state) => ({ sidebarCollapsed: !state.sidebarCollapsed })),
  sessionDialogOpen: false,
  setSessionDialogOpen: (open) => set({ sessionDialogOpen: open }),
  rateLimit: null,
  updateRateLimit: (snapshot) => set({ rateLimit: snapshot }),
  traces: [],
  recordTrace: (trace) =>
    set((state) => ({
      traces: [trace, ...state.traces].slice(0, MAX_TRACES),
    })),
  clearTraces: () => set({ traces: [] }),
  activeThreadId: "",
  setActiveThreadId: (threadId) => set({ activeThreadId: threadId }),
  localThreads: [],
  upsertLocalThread: (entry) =>
    set((state) => {
      const normalized = entry.threadId.trim();
      if (!normalized) {
        return state;
      }
      const next = [
        { ...entry, threadId: normalized },
        ...state.localThreads.filter((item) => item.threadId !== normalized),
      ].slice(0, MAX_LOCAL_THREADS);
      return {
        activeThreadId: normalized,
        localThreads: next,
      };
    }),
  clearLocalThreads: () => set({ localThreads: [], activeThreadId: "" }),
}));
