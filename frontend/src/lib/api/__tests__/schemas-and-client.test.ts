import { beforeEach, describe, expect, it, vi } from "vitest";
import { ApiClientError, apiRequest } from "@/lib/api/client";
import {
  AgentRunResponseSchema,
  HealthResponseSchema,
  KnowledgeStatsResponseSchema,
  MCPHealthResponseSchema,
  OrchestrationRunResponseSchema,
  PendingApprovalResponseSchema,
  ProviderStatusResponseSchema,
  ReplayResultSchema,
  SessionStateResponseSchema,
} from "@/lib/api/schemas";
import { useStudioStore } from "@/stores/studio-store";

describe("Reconciled API schemas and telemetry-aware client", () => {
  beforeEach(() => {
    useStudioStore.setState({ rateLimit: null, traces: [] });
    vi.restoreAllMocks();
  });

  it("validates HealthResponse and unverified SessionStateResponse contracts", () => {
    const health = HealthResponseSchema.parse({
      status: "healthy",
      app_name: "Multi-Agent Orchestration Platform",
      version: "1.0.0",
      environment: "development",
      dependencies: { checkpointer: "ok (memory)" },
      timestamp: "2026-11-27T10:00:00Z",
    });
    expect(health.dependencies?.checkpointer).toBe("ok (memory)");

    const session = SessionStateResponseSchema.parse({
      authenticated: false,
      has_token: true,
      verification_status: "unverified",
      dev_binding_enabled: true,
      auth_mode_hint: "jwt",
      cookie_name: "orch_access_token",
      unverified_claims: {
        sub: "user-1",
        tenant_id: "default",
        roles: ["operator"],
        is_admin: false,
        exp: 1999999999,
        iss: null,
        jti_present: true,
      },
    });
    expect(session.authenticated).toBe(false);
    expect(session.verification_status).toBe("unverified");
  });

  it("validates reconciled FastAPI orchestration, agent, HITL, knowledge, MCP, and provider schemas", () => {
    const orch = OrchestrationRunResponseSchema.parse({
      task: "Analyze revenue",
      answer: "Complete",
      thread_id: "thread-1",
      agents_used: ["research"],
      status: "completed",
      execution_time_seconds: 1.25,
      memories_used: [],
      pending_approval: null,
    });
    expect(orch.agents_used).toEqual(["research"]);

    const replay = ReplayResultSchema.parse({
      success: true,
      source_thread_id: "thread-1",
      replay_thread_id: "thread-2",
      status: "completed",
      answer: "Forked answer",
      agents_used: ["data"],
      is_interrupted: false,
    });
    expect(replay.replay_thread_id).toBe("thread-2");

    const agent = AgentRunResponseSchema.parse({
      task: "2+2",
      answer: "4",
      tool_calls: [
        {
          tool_name: "calculator",
          arguments: { expr: "2+2" },
          result: 4,
          success: true,
          duration_ms: 1.2,
        },
      ],
      model: "mock-model",
      status: "completed",
      execution_time_seconds: 0.05,
    });
    expect(agent.tool_calls[0]?.tool_name).toBe("calculator");

    const hitl = PendingApprovalResponseSchema.parse({
      thread_id: "thread-1",
      has_pending_approval: true,
      request: {
        interrupt_id: "int-1",
        thread_id: "thread-1",
        action_type: "http_get",
        reason: "External HTTP requires review",
        level: "approve_action",
        available_decisions: ["approve", "reject"],
        created_at: "2026-11-27T10:00:00Z",
      },
    });
    expect(hitl.request?.interrupt_id).toBe("int-1");

    const providers = ProviderStatusResponseSchema.parse({
      active_provider: "mock",
      providers: {
        mock: { configured: true, model: "mock-model" },
        openai: { configured: false, model: "gpt-4o-mini" },
      },
    });
    expect(providers.providers.mock?.configured).toBe(true);

    const mcpHealth = MCPHealthResponseSchema.parse({
      enabled: true,
      servers: { local: "connected" },
    });
    expect(mcpHealth.enabled).toBe(true);

    const knowledgeStats = KnowledgeStatsResponseSchema.parse({
      total_chunks: 12,
      total_documents: 3,
      embedding_provider: "hash",
      embedding_dimension: 384,
      vector_store: "chroma",
    });
    expect(knowledgeStats.vector_store).toBe("chroma");
  });

  it("extracts X-Execution-ID, X-Trace-ID, and X-RateLimit-* headers into store", async () => {
    const mockHeaders = new Headers({
      "content-type": "application/json",
      "x-execution-id": "exec-abc",
      "x-trace-id": "trace-xyz",
      "x-ratelimit-limit": "60",
      "x-ratelimit-remaining": "58",
      "x-ratelimit-reset": "1795780000",
    });

    vi.spyOn(globalThis, "fetch").mockResolvedValue(
      new Response(
        JSON.stringify({
          status: "healthy",
          app_name: "Multi-Agent Orchestration Platform",
          version: "1.0.0",
          environment: "test",
          dependencies: { llm_provider: "ok" },
          timestamp: "2026-11-27T10:15:00Z",
        }),
        { status: 200, headers: mockHeaders },
      ),
    );

    const { data, telemetry } = await apiRequest("/api/proxy/v1/health", {
      method: "GET",
      schema: HealthResponseSchema,
    });

    expect(data.app_name).toBe("Multi-Agent Orchestration Platform");
    expect(telemetry.executionId).toBe("exec-abc");
    expect(telemetry.traceId).toBe("trace-xyz");

    const state = useStudioStore.getState();
    expect(state.rateLimit?.limit).toBe(60);
    expect(state.rateLimit?.remaining).toBe(58);
    expect(state.traces).toHaveLength(1);
    expect(state.traces[0]?.executionId).toBe("exec-abc");
  });

  it("throws typed ApiClientError with Retry-After details on HTTP 429", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValue(
      new Response(JSON.stringify({ detail: "Rate limit exceeded" }), {
        status: 429,
        headers: {
          "content-type": "application/json",
          "retry-after": "12",
          "x-ratelimit-remaining": "0",
        },
      }),
    );

    await expect(
      apiRequest("/api/proxy/v1/health", {
        method: "GET",
        schema: HealthResponseSchema,
      }),
    ).rejects.toMatchObject({
      name: "ApiClientError",
      status: 429,
      detail: "Rate limit exceeded",
      retryAfterSeconds: 12,
    } satisfies Partial<ApiClientError>);
  });
});
