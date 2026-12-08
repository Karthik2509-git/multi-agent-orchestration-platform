"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ApiClientError, apiRequest, type ApiCallTelemetry } from "@/lib/api/client";

function isTransientBackendInitError(error: unknown): boolean {
  return (
    error instanceof ApiClientError &&
    (error.status === 500 || error.status === 502 || error.status === 503)
  );
}
import {
  AgentRunResponseSchema,
  DocumentDeleteResponseSchema,
  DocumentIngestResponseSchema,
  DocumentListResponseSchema,
  HealthResponseSchema,
  KnowledgeQueryResponseSchema,
  KnowledgeSearchResponseSchema,
  KnowledgeStatsResponseSchema,
  MCPHealthResponseSchema,
  MCPToolsListResponseSchema,
  MemoryConsolidationResponseSchema,
  MemoryDeleteResponseSchema,
  MemoryListResponseSchema,
  MemoryResponseSchema,
  MemorySearchResponseSchema,
  MemoryStatsResponseSchema,
  OrchestrationRunResponseSchema,
  PendingApprovalResponseSchema,
  ProviderStatusResponseSchema,
  ReplayResultSchema,
  ResumeTaskResponseSchema,
  SessionStateResponseSchema,
  TokenRevokeResponseSchema,
  type AgentRunRequest,
  type AgentRunResponse,
  type DocumentDeleteResponse,
  type DocumentIngestResponse,
  type DocumentIngestTextRequest,
  type KnowledgeQueryRequest,
  type KnowledgeQueryResponse,
  type KnowledgeSearchRequest,
  type KnowledgeSearchResponse,
  type MemoryConsolidationResponse,
  type MemoryCreateRequest,
  type MemoryDeleteResponse,
  type MemoryResponse,
  type MemorySearchRequest,
  type MemorySearchResponse,
  type MemoryType,
  type OrchestrationRunRequest,
  type OrchestrationRunResponse,
  type ReplayRequest,
  type ReplayResult,
  type ResumeTaskRequest,
  type ResumeTaskResponse,
} from "@/lib/api/schemas";

export interface MutationResultWithTelemetry<T> {
  data: T;
  telemetry: ApiCallTelemetry;
}

export const queryKeys = {
  health: ["backend", "health"] as const,
  liveness: ["backend", "liveness"] as const,
  session: ["auth", "session"] as const,
  hitlPending: (threadId: string) => ["hitl", "pending", threadId] as const,
  knowledgeDocuments: ["knowledge", "documents"] as const,
  knowledgeStats: ["knowledge", "stats"] as const,
  memories: (params: {
    scopeId?: string;
    memoryType?: MemoryType | "";
    limit?: number;
    offset?: number;
  }) => ["memory", "list", params] as const,
  memoryStats: (scopeId?: string) => ["memory", "stats", scopeId || "all"] as const,
  llmProviders: ["capabilities", "llm-providers"] as const,
  mcpHealth: ["capabilities", "mcp-health"] as const,
  mcpTools: ["capabilities", "mcp-tools"] as const,
};

/** Live readiness & dependency status from FastAPI GET /api/v1/health via BFF proxy. */
export function useBackendHealth() {
  return useQuery({
    queryKey: queryKeys.health,
    queryFn: async ({ signal }) => {
      const result = await apiRequest("/api/proxy/v1/health", {
        method: "GET",
        schema: HealthResponseSchema,
        signal,
      });
      return result.data;
    },
    refetchInterval: 30_000,
    retry: 1,
  });
}

/** FastAPI lightweight liveness probe via GET /api/proxy/health. */
export function useBackendLiveness() {
  return useQuery({
    queryKey: queryKeys.liveness,
    queryFn: async ({ signal }) => {
      const result = await apiRequest("/api/proxy/health", {
        method: "GET",
        schema: HealthResponseSchema,
        signal,
      });
      return result.data;
    },
    refetchInterval: 60_000,
    retry: 1,
  });
}

/** Read current HTTPOnly cookie session state without exposing the raw bearer token. */
export function useSessionState() {
  return useQuery({
    queryKey: queryKeys.session,
    queryFn: async ({ signal }) => {
      const result = await apiRequest("/api/auth/session", {
        method: "GET",
        schema: SessionStateResponseSchema,
        signal,
      });
      return result.data;
    },
    staleTime: 10_000,
    retry: false,
  });
}

/** Bind a local development JWT bearer token into the server-managed HTTPOnly cookie. */
export function useBindSessionToken() {
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: async (payload: { token: string }) => {
      const result = await apiRequest("/api/auth/session", {
        method: "POST",
        body: payload,
        schema: SessionStateResponseSchema,
      });
      return result.data;
    },
    onSuccess: (data) => {
      queryClient.setQueryData(queryKeys.session, data);
      void queryClient.invalidateQueries({ queryKey: queryKeys.health });
    },
  });
}

/** Clear the browser HTTPOnly session cookie locally without revoking on FastAPI. */
export function useClearSessionCookie() {
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: async () => {
      const result = await apiRequest("/api/auth/session", {
        method: "DELETE",
        schema: SessionStateResponseSchema,
      });
      return result.data;
    },
    onSuccess: (data) => {
      queryClient.setQueryData(queryKeys.session, data);
    },
  });
}

/** Call FastAPI POST /api/v1/auth/revoke through the BFF and clear the session cookie. */
export function useRevokeSessionToken() {
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: async (payload?: { jti?: string; issuer?: string; exp?: number }) => {
      const result = await apiRequest("/api/auth/revoke", {
        method: "POST",
        body: payload ?? {},
        schema: TokenRevokeResponseSchema,
      });
      return result.data;
    },
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: queryKeys.session });
    },
  });
}

/** Execute multi-agent supervisor workflow via POST /api/proxy/v1/orchestration/run. */
export function useOrchestrationRun() {
  const queryClient = useQueryClient();

  return useMutation<MutationResultWithTelemetry<OrchestrationRunResponse>, Error, OrchestrationRunRequest>({
    mutationFn: async (payload) => {
      return apiRequest("/api/proxy/v1/orchestration/run", {
        method: "POST",
        body: payload,
        schema: OrchestrationRunResponseSchema,
      });
    },
    onSuccess: (result) => {
      const threadId = result.data.thread_id?.trim();
      if (threadId) {
        void queryClient.invalidateQueries({
          queryKey: queryKeys.hitlPending(threadId),
        });
      }
    },
  });
}

/** Execute single-agent dynamic tool loop via POST /api/proxy/v1/agent/run. */
export function useAgentRun() {
  return useMutation<MutationResultWithTelemetry<AgentRunResponse>, Error, AgentRunRequest>({
    mutationFn: async (payload) => {
      return apiRequest("/api/proxy/v1/agent/run", {
        method: "POST",
        body: payload,
        schema: AgentRunResponseSchema,
      });
    },
  });
}

/** Inspect pending HITL interrupt details for a known thread_id via GET /api/proxy/v1/hitl/pending/{thread_id}. */
export function usePendingApproval(threadId: string) {
  const normalized = threadId.trim();
  return useQuery({
    queryKey: queryKeys.hitlPending(normalized),
    queryFn: async ({ signal }) => {
      const result = await apiRequest(
        `/api/proxy/v1/hitl/pending/${encodeURIComponent(normalized)}`,
        {
          method: "GET",
          schema: PendingApprovalResponseSchema,
          signal,
        },
      );
      return result;
    },
    enabled: normalized.length > 0,
    retry: false,
  });
}

/** Submit human decision to resume an interrupted LangGraph thread via POST /api/proxy/v1/hitl/resume/{thread_id}. */
export function useResumeHitlTask() {
  const queryClient = useQueryClient();

  return useMutation<
    MutationResultWithTelemetry<ResumeTaskResponse>,
    Error,
    { threadId: string; payload: ResumeTaskRequest }
  >({
    mutationFn: async ({ threadId, payload }) => {
      return apiRequest(
        `/api/proxy/v1/hitl/resume/${encodeURIComponent(threadId.trim())}`,
        {
          method: "POST",
          body: payload,
          schema: ResumeTaskResponseSchema,
        },
      );
    },
    onSuccess: (_, variables) => {
      void queryClient.invalidateQueries({
        queryKey: queryKeys.hitlPending(variables.threadId.trim()),
      });
    },
  });
}

// ---------------------------------------------------------------------------
// Increment 3 Hooks: Replay, Knowledge & RAG, Semantic Memory, Capabilities
// ---------------------------------------------------------------------------

/** Fork & replay an existing checkpointed execution via POST /api/proxy/v1/orchestration/replay (Admin-gated). */
export function useReplayOrchestration() {
  return useMutation<MutationResultWithTelemetry<ReplayResult>, Error, ReplayRequest>({
    mutationFn: async (payload) => {
      return apiRequest("/api/proxy/v1/orchestration/replay", {
        method: "POST",
        body: payload,
        schema: ReplayResultSchema,
      });
    },
  });
}

/** List ingested documents in the knowledge base via GET /api/proxy/v1/knowledge/documents. */
export function useKnowledgeDocuments() {
  return useQuery({
    queryKey: queryKeys.knowledgeDocuments,
    queryFn: async ({ signal }) => {
      return apiRequest("/api/proxy/v1/knowledge/documents", {
        method: "GET",
        schema: DocumentListResponseSchema,
        signal,
      });
    },
    retry: (failureCount, err) => failureCount < 2 && isTransientBackendInitError(err),
    retryDelay: (attemptIndex) => Math.min(900 * (attemptIndex + 1), 2200),
  });
}

/** Fetch knowledge base operational stats via GET /api/proxy/v1/knowledge/stats. */
export function useKnowledgeStats(options?: { enabled?: boolean }) {
  return useQuery({
    queryKey: queryKeys.knowledgeStats,
    queryFn: async ({ signal }) => {
      return apiRequest("/api/proxy/v1/knowledge/stats", {
        method: "GET",
        schema: KnowledgeStatsResponseSchema,
        signal,
      });
    },
    enabled: options?.enabled ?? true,
    retry: (failureCount, err) => failureCount < 2 && isTransientBackendInitError(err),
    retryDelay: (attemptIndex) => Math.min(900 * (attemptIndex + 1), 2200),
  });
}

/** Ingest raw text or markdown into the knowledge base via POST /api/proxy/v1/knowledge/documents. */
export function useIngestKnowledgeText() {
  const queryClient = useQueryClient();
  return useMutation<
    MutationResultWithTelemetry<DocumentIngestResponse>,
    Error,
    DocumentIngestTextRequest
  >({
    mutationFn: async (payload) => {
      return apiRequest("/api/proxy/v1/knowledge/documents", {
        method: "POST",
        body: payload,
        schema: DocumentIngestResponseSchema,
      });
    },
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: queryKeys.knowledgeDocuments });
      void queryClient.invalidateQueries({ queryKey: queryKeys.knowledgeStats });
    },
  });
}

/** Upload and ingest a file via multipart FormData POST /api/proxy/v1/knowledge/documents/upload. */
export function useUploadKnowledgeFile() {
  const queryClient = useQueryClient();
  return useMutation<MutationResultWithTelemetry<DocumentIngestResponse>, Error, File>({
    mutationFn: async (file) => {
      const formData = new FormData();
      formData.append("file", file);
      return apiRequest("/api/proxy/v1/knowledge/documents/upload", {
        method: "POST",
        body: formData,
        schema: DocumentIngestResponseSchema,
      });
    },
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: queryKeys.knowledgeDocuments });
      void queryClient.invalidateQueries({ queryKey: queryKeys.knowledgeStats });
    },
  });
}

/** Delete all chunks for a document ID via DELETE /api/proxy/v1/knowledge/documents/{document_id}. */
export function useDeleteKnowledgeDocument() {
  const queryClient = useQueryClient();
  return useMutation<MutationResultWithTelemetry<DocumentDeleteResponse>, Error, string>({
    mutationFn: async (documentId) => {
      return apiRequest(
        `/api/proxy/v1/knowledge/documents/${encodeURIComponent(documentId.trim())}`,
        {
          method: "DELETE",
          schema: DocumentDeleteResponseSchema,
        },
      );
    },
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: queryKeys.knowledgeDocuments });
      void queryClient.invalidateQueries({ queryKey: queryKeys.knowledgeStats });
    },
  });
}

/** Execute hybrid knowledge chunk search via POST /api/proxy/v1/knowledge/search. */
export function useSearchKnowledge() {
  return useMutation<
    MutationResultWithTelemetry<KnowledgeSearchResponse>,
    Error,
    KnowledgeSearchRequest
  >({
    mutationFn: async (payload) => {
      return apiRequest("/api/proxy/v1/knowledge/search", {
        method: "POST",
        body: payload,
        schema: KnowledgeSearchResponseSchema,
      });
    },
  });
}

/** Execute grounded RAG question answering with citations via POST /api/proxy/v1/knowledge/query. */
export function useQueryKnowledge() {
  return useMutation<
    MutationResultWithTelemetry<KnowledgeQueryResponse>,
    Error,
    KnowledgeQueryRequest
  >({
    mutationFn: async (payload) => {
      return apiRequest("/api/proxy/v1/knowledge/query", {
        method: "POST",
        body: payload,
        schema: KnowledgeQueryResponseSchema,
      });
    },
  });
}

/** List persisted memory records with pagination and optional scope/type filters. */
export function useMemoryList(params: {
  scopeId?: string;
  memoryType?: MemoryType | "";
  limit?: number;
  offset?: number;
}) {
  return useQuery({
    queryKey: queryKeys.memories(params),
    queryFn: async ({ signal }) => {
      const search = new URLSearchParams();
      if (params.scopeId?.trim()) {
        search.set("scope_id", params.scopeId.trim());
      }
      if (params.memoryType) {
        search.set("memory_type", params.memoryType);
      }
      if (typeof params.limit === "number") {
        search.set("limit", String(params.limit));
      }
      if (typeof params.offset === "number") {
        search.set("offset", String(params.offset));
      }
      const qs = search.toString();
      return apiRequest(`/api/proxy/v1/memory${qs ? `?${qs}` : ""}`, {
        method: "GET",
        schema: MemoryListResponseSchema,
        signal,
      });
    },
    retry: false,
  });
}

/** Fetch memory statistics via GET /api/proxy/v1/memory/stats. */
export function useMemoryStats(scopeId?: string) {
  return useQuery({
    queryKey: queryKeys.memoryStats(scopeId),
    queryFn: async ({ signal }) => {
      const search = new URLSearchParams();
      if (scopeId?.trim()) {
        search.set("scope_id", scopeId.trim());
      }
      const qs = search.toString();
      return apiRequest(`/api/proxy/v1/memory/stats${qs ? `?${qs}` : ""}`, {
        method: "GET",
        schema: MemoryStatsResponseSchema,
        signal,
      });
    },
    retry: false,
  });
}

/** Create a new memory record via POST /api/proxy/v1/memory. */
export function useCreateMemory() {
  const queryClient = useQueryClient();
  return useMutation<MutationResultWithTelemetry<MemoryResponse>, Error, MemoryCreateRequest>({
    mutationFn: async (payload) => {
      return apiRequest("/api/proxy/v1/memory", {
        method: "POST",
        body: payload,
        schema: MemoryResponseSchema,
      });
    },
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["memory"] });
    },
  });
}

/** Delete a memory record via DELETE /api/proxy/v1/memory/{memory_id}. */
export function useDeleteMemory() {
  const queryClient = useQueryClient();
  return useMutation<
    MutationResultWithTelemetry<MemoryDeleteResponse>,
    Error,
    { memoryId: string; scopeId?: string }
  >({
    mutationFn: async ({ memoryId, scopeId }) => {
      const search = new URLSearchParams();
      if (scopeId?.trim()) {
        search.set("scope_id", scopeId.trim());
      }
      const qs = search.toString();
      return apiRequest(
        `/api/proxy/v1/memory/${encodeURIComponent(memoryId.trim())}${qs ? `?${qs}` : ""}`,
        {
          method: "DELETE",
          schema: MemoryDeleteResponseSchema,
        },
      );
    },
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["memory"] });
    },
  });
}

/** Execute semantic memory search via POST /api/proxy/v1/memory/search. */
export function useSearchMemories() {
  return useMutation<MutationResultWithTelemetry<MemorySearchResponse>, Error, MemorySearchRequest>(
    {
      mutationFn: async (payload) => {
        return apiRequest("/api/proxy/v1/memory/search", {
          method: "POST",
          body: payload,
          schema: MemorySearchResponseSchema,
        });
      },
    },
  );
}

/** Consolidate duplicate and expired memories in a scope via POST /api/proxy/v1/memory/consolidate. */
export function useConsolidateMemories() {
  const queryClient = useQueryClient();
  return useMutation<MutationResultWithTelemetry<MemoryConsolidationResponse>, Error, string>({
    mutationFn: async (scopeId) => {
      const normalized = scopeId.trim() || "default";
      return apiRequest(
        `/api/proxy/v1/memory/consolidate?scope_id=${encodeURIComponent(normalized)}`,
        {
          method: "POST",
          schema: MemoryConsolidationResponseSchema,
        },
      );
    },
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["memory"] });
    },
  });
}

/** Fetch read-only LLM provider readiness via GET /api/proxy/v1/llm/providers. */
export function useLlmProviders() {
  return useQuery({
    queryKey: queryKeys.llmProviders,
    queryFn: async ({ signal }) => {
      return apiRequest("/api/proxy/v1/llm/providers", {
        method: "GET",
        schema: ProviderStatusResponseSchema,
        signal,
      });
    },
    retry: false,
  });
}

/** Fetch MCP subsystem enablement & server health via GET /api/proxy/v1/mcp/health. */
export function useMcpHealth() {
  return useQuery({
    queryKey: queryKeys.mcpHealth,
    queryFn: async ({ signal }) => {
      return apiRequest("/api/proxy/v1/mcp/health", {
        method: "GET",
        schema: MCPHealthResponseSchema,
        signal,
      });
    },
    retry: false,
  });
}

/** Fetch discovered MCP tools grouped by configured server via GET /api/proxy/v1/mcp/tools. */
export function useMcpTools() {
  return useQuery({
    queryKey: queryKeys.mcpTools,
    queryFn: async ({ signal }) => {
      return apiRequest("/api/proxy/v1/mcp/tools", {
        method: "GET",
        schema: MCPToolsListResponseSchema,
        signal,
      });
    },
    retry: false,
  });
}
