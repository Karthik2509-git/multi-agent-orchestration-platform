import { z } from "zod";

/**
 * Zod runtime contracts reconciled directly with FastAPI backend Pydantic schemas under
 * `src/app/models/schemas/`, `src/app/hitl/models.py`, `src/app/replay/models.py`,
 * `src/app/memory/models.py`, and `src/app/api/v1/endpoints/auth.py`.
 */

// ---------------------------------------------------------------------------
// Health & Readiness (`GET /health`, `GET /api/v1/health`)
// ---------------------------------------------------------------------------

export const HealthResponseSchema = z.object({
  status: z.string(),
  app_name: z.string(),
  version: z.string(),
  environment: z.string(),
  dependencies: z.record(z.string(), z.string()).nullable().optional(),
  timestamp: z.string(),
});
export type HealthResponse = z.infer<typeof HealthResponseSchema>;

// ---------------------------------------------------------------------------
// BFF Session State & Backend Auth Revocation (`POST /api/v1/auth/revoke`)
// ---------------------------------------------------------------------------

export const SessionPrincipalSchema = z.object({
  sub: z.string().nullable(),
  tenant_id: z.string().nullable(),
  roles: z.array(z.string()),
  is_admin: z.boolean(),
  exp: z.number().nullable(),
  iss: z.string().nullable(),
  jti_present: z.boolean(),
});
export type SessionPrincipal = z.infer<typeof SessionPrincipalSchema>;

export const SessionStateResponseSchema = z.object({
  authenticated: z.literal(false),
  has_token: z.boolean(),
  verification_status: z.enum(["none", "unverified", "expired"]),
  dev_binding_enabled: z.boolean(),
  auth_mode_hint: z.string(),
  cookie_name: z.string(),
  unverified_claims: SessionPrincipalSchema.nullable(),
});
export type SessionStateResponse = z.infer<typeof SessionStateResponseSchema>;

export const TokenRevokeRequestSchema = z.object({
  jti: z.string().trim().min(1).optional(),
  issuer: z.string().optional(),
  exp: z.number().int().optional(),
});
export type TokenRevokeRequest = z.infer<typeof TokenRevokeRequestSchema>;

export const TokenRevokeResponseSchema = z.object({
  status: z.string(),
  ttl_seconds: z.number(),
});
export type TokenRevokeResponse = z.infer<typeof TokenRevokeResponseSchema>;

// ---------------------------------------------------------------------------
// Orchestration & Replay (`POST /api/v1/orchestration/run`, `/replay`)
// ---------------------------------------------------------------------------

export const OrchestrationRunRequestSchema = z.object({
  task: z.string().min(1),
  thread_id: z.string().nullable().optional(),
  scope_id: z.string().default("default").optional(),
  require_human_review: z.boolean().default(false).optional(),
});
export type OrchestrationRunRequest = z.infer<typeof OrchestrationRunRequestSchema>;

export const OrchestrationRunResponseSchema = z.object({
  task: z.string(),
  answer: z.string(),
  thread_id: z.string().nullable().optional(),
  agents_used: z.array(z.string()).default([]),
  status: z.string().default("completed"),
  execution_time_seconds: z.number().nonnegative(),
  memories_used: z.array(z.record(z.string(), z.unknown())).default([]),
  pending_approval: z.record(z.string(), z.unknown()).nullable().optional(),
  metadata: z.record(z.string(), z.unknown()).nullable().optional(),
});
export type OrchestrationRunResponse = z.infer<typeof OrchestrationRunResponseSchema>;

export const ModelOverrideSchema = z.object({
  provider: z.enum(["mock", "openrouter", "gemini", "groq", "openai"]),
  model: z.string().max(64).nullable().optional(),
});
export type ModelOverride = z.infer<typeof ModelOverrideSchema>;

export const MockToolResultSchema = z.object({
  success: z.boolean().default(true),
  data: z.record(z.string(), z.unknown()).nullable().optional(),
  error: z.string().nullable().optional(),
  error_category: z.string().nullable().optional(),
});
export type MockToolResult = z.infer<typeof MockToolResultSchema>;

export const ReplayModificationSchema = z.object({
  task_override: z.string().max(5000).nullable().optional(),
  model_override: ModelOverrideSchema.nullable().optional(),
  supervisor_route_override: z.enum(["research", "data", "code", "final"]).nullable().optional(),
  mock_tool_results: z.record(z.string(), MockToolResultSchema).nullable().optional(),
  scope_id_override: z.string().max(64).nullable().optional(),
});
export type ReplayModification = z.infer<typeof ReplayModificationSchema>;

export const ReplayRequestSchema = z.object({
  source_thread_id: z.string().min(1).max(128),
  modifications: ReplayModificationSchema.nullable().optional(),
});
export type ReplayRequest = z.infer<typeof ReplayRequestSchema>;

export const ReplayResultSchema = z.object({
  success: z.boolean(),
  source_thread_id: z.string(),
  replay_thread_id: z.string().nullable().optional(),
  status: z.string().default("completed"),
  applied_modifications: z.record(z.string(), z.unknown()).default({}),
  answer: z.string().nullable().optional(),
  agents_used: z.array(z.string()).default([]),
  execution_time_seconds: z.number().nonnegative().nullable().optional(),
  is_interrupted: z.boolean().default(false),
  pending_approval: z.record(z.string(), z.unknown()).nullable().optional(),
  error: z.string().nullable().optional(),
  error_category: z.string().nullable().optional(),
  metadata: z.record(z.string(), z.unknown()).default({}),
});
export type ReplayResult = z.infer<typeof ReplayResultSchema>;

// ---------------------------------------------------------------------------
// Direct Single-Agent Execution (`POST /api/v1/agent/run`)
// ---------------------------------------------------------------------------

export const ToolCallSummarySchema = z.object({
  tool_name: z.string(),
  arguments: z.record(z.string(), z.unknown()).default({}),
  result: z.unknown().nullable().optional(),
  success: z.boolean(),
  error: z.string().nullable().optional(),
  duration_ms: z.number(),
});
export type ToolCallSummary = z.infer<typeof ToolCallSummarySchema>;

export const AgentRunRequestSchema = z.object({
  task: z.string().min(1).max(2000),
});
export type AgentRunRequest = z.infer<typeof AgentRunRequestSchema>;

export const AgentRunResponseSchema = z.object({
  task: z.string(),
  answer: z.string(),
  tool_calls: z.array(ToolCallSummarySchema).default([]),
  model: z.string(),
  status: z.string(),
  execution_time_seconds: z.number(),
});
export type AgentRunResponse = z.infer<typeof AgentRunResponseSchema>;

// ---------------------------------------------------------------------------
// HITL Governance (`GET /api/v1/hitl/pending/{thread_id}`, `POST /api/v1/hitl/resume/{thread_id}`)
// ---------------------------------------------------------------------------

export const ApprovalLevelSchema = z.enum([
  "notify",
  "approve_action",
  "approve_plan",
  "take_over",
]);
export type ApprovalLevel = z.infer<typeof ApprovalLevelSchema>;

export const ApprovalDecisionSchema = z.enum([
  "approve",
  "reject",
  "modify",
  "take_over",
]);
export type ApprovalDecision = z.infer<typeof ApprovalDecisionSchema>;

export const HITLRequestSchema = z.object({
  interrupt_id: z.string(),
  thread_id: z.string(),
  action_type: z.string(),
  action_details: z.record(z.string(), z.unknown()).default({}),
  reason: z.string(),
  context_summary: z.string().default(""),
  level: ApprovalLevelSchema.default("approve_action"),
  available_decisions: z
    .array(ApprovalDecisionSchema)
    .default(["approve", "reject", "modify", "take_over"]),
  created_at: z.string(),
});
export type HITLRequest = z.infer<typeof HITLRequestSchema>;

export const PendingApprovalResponseSchema = z.object({
  thread_id: z.string(),
  has_pending_approval: z.boolean(),
  request: HITLRequestSchema.nullable().optional(),
});
export type PendingApprovalResponse = z.infer<typeof PendingApprovalResponseSchema>;

export const ResumeTaskRequestSchema = z.object({
  decision: ApprovalDecisionSchema,
  feedback: z.string().nullable().optional(),
  modified_action: z.record(z.string(), z.unknown()).nullable().optional(),
  override_output: z.string().nullable().optional(),
  interrupt_id: z.string().nullable().optional(),
});
export type ResumeTaskRequest = z.infer<typeof ResumeTaskRequestSchema>;

export const ResumeTaskResponseSchema = z.object({
  thread_id: z.string(),
  status: z.string(),
  answer: z.string(),
  agents_used: z.array(z.string()).default([]),
  execution_time_seconds: z.number().default(0),
  pending_approval: HITLRequestSchema.nullable().optional(),
  metadata: z.record(z.string(), z.unknown()).nullable().optional(),
});
export type ResumeTaskResponse = z.infer<typeof ResumeTaskResponseSchema>;

// ---------------------------------------------------------------------------
// Knowledge & RAG (`GET/POST/DELETE /api/v1/knowledge/*`)
// ---------------------------------------------------------------------------

export const DocumentIngestTextRequestSchema = z.object({
  content: z.string().min(1),
  filename: z.string().default("document.txt").optional(),
  metadata: z.record(z.string(), z.unknown()).optional(),
});
export type DocumentIngestTextRequest = z.infer<typeof DocumentIngestTextRequestSchema>;

export const DocumentIngestResponseSchema = z.object({
  document_id: z.string(),
  filename: z.string(),
  message: z.string(),
  created_at: z.string(),
});
export type DocumentIngestResponse = z.infer<typeof DocumentIngestResponseSchema>;

export const DocumentListItemSchema = z.object({
  document_id: z.string(),
  filename: z.string(),
  source: z.string(),
  file_type: z.string(),
  page_count: z.number().nullable().optional(),
  chunk_count: z.number(),
  created_at: z.unknown().nullable().optional(),
});
export type DocumentListItem = z.infer<typeof DocumentListItemSchema>;

export const DocumentListResponseSchema = z.object({
  documents: z.array(DocumentListItemSchema),
  total: z.number(),
});
export type DocumentListResponse = z.infer<typeof DocumentListResponseSchema>;

export const DocumentDeleteResponseSchema = z.object({
  document_id: z.string(),
  chunks_deleted: z.number(),
  message: z.string(),
});
export type DocumentDeleteResponse = z.infer<typeof DocumentDeleteResponseSchema>;

export const KnowledgeSearchRequestSchema = z.object({
  query: z.string().min(1),
  top_k: z.number().int().min(1).max(50).default(5).optional(),
  strategy: z.enum(["rrf", "weighted", "semantic", "bm25"]).default("rrf").optional(),
  filter_metadata: z.record(z.string(), z.unknown()).nullable().optional(),
});
export type KnowledgeSearchRequest = z.infer<typeof KnowledgeSearchRequestSchema>;

export const KnowledgeSearchResultItemSchema = z.object({
  chunk_id: z.string(),
  document_id: z.string(),
  source: z.string(),
  page_number: z.number().nullable().optional(),
  score: z.number(),
  source_type: z.string(),
  content: z.string(),
});
export type KnowledgeSearchResultItem = z.infer<typeof KnowledgeSearchResultItemSchema>;

export const KnowledgeSearchResponseSchema = z.object({
  query: z.string(),
  count: z.number(),
  results: z.array(KnowledgeSearchResultItemSchema),
});
export type KnowledgeSearchResponse = z.infer<typeof KnowledgeSearchResponseSchema>;

export const CitationItemSchema = z.object({
  document_id: z.string(),
  source: z.string(),
  page_number: z.number().nullable().optional(),
  chunk_id: z.string(),
  score: z.number(),
  snippet: z.string(),
});
export type CitationItem = z.infer<typeof CitationItemSchema>;

export const KnowledgeQueryRequestSchema = z.object({
  query: z.string().min(1),
  top_k: z.number().int().min(1).max(20).default(5).optional(),
  system_prompt: z.string().nullable().optional(),
  filter_metadata: z.record(z.string(), z.unknown()).nullable().optional(),
});
export type KnowledgeQueryRequest = z.infer<typeof KnowledgeQueryRequestSchema>;

export const KnowledgeQueryResponseSchema = z.object({
  query: z.string(),
  answer: z.string(),
  citations: z.array(CitationItemSchema),
  model: z.string().nullable().optional(),
  usage: z.record(z.string(), z.number()).nullable().optional(),
});
export type KnowledgeQueryResponse = z.infer<typeof KnowledgeQueryResponseSchema>;

export const KnowledgeStatsResponseSchema = z.object({
  total_chunks: z.number(),
  total_documents: z.number(),
  embedding_provider: z.string(),
  embedding_dimension: z.number(),
  vector_store: z.string(),
});
export type KnowledgeStatsResponse = z.infer<typeof KnowledgeStatsResponseSchema>;

// ---------------------------------------------------------------------------
// Long-Term Memory (`GET/POST/DELETE /api/v1/memory/*`)
// ---------------------------------------------------------------------------

export const MemoryTypeSchema = z.enum([
  "user_preference",
  "task_lesson",
  "successful_strategy",
  "domain_fact",
  "task_summary",
]);
export type MemoryType = z.infer<typeof MemoryTypeSchema>;

export const MemoryRecordSchema = z.object({
  id: z.string(),
  scope_id: z.string().default("default"),
  owner_id: z.string().nullable().optional(),
  tenant_id: z.string().nullable().optional(),
  content: z.string(),
  memory_type: MemoryTypeSchema.default("domain_fact"),
  importance: z.number().min(0).max(1).default(0.5),
  access_count: z.number().int().nonnegative().default(0),
  created_at: z.string(),
  updated_at: z.string(),
  last_accessed_at: z.string(),
  expires_at: z.string().nullable().optional(),
  source_task_ids: z.array(z.string()).default([]),
  metadata: z.record(z.string(), z.unknown()).default({}),
  embedding: z.array(z.number()).nullable().optional(),
});
export type MemoryRecord = z.infer<typeof MemoryRecordSchema>;

export const MemoryCreateRequestSchema = z.object({
  content: z.string().min(1),
  scope_id: z.string().default("default").optional(),
  memory_type: MemoryTypeSchema.default("domain_fact").optional(),
  importance: z.number().min(0).max(1).default(0.5).optional(),
  expires_at: z.string().nullable().optional(),
  source_task_id: z.string().nullable().optional(),
  metadata: z.record(z.string(), z.unknown()).optional(),
});
export type MemoryCreateRequest = z.infer<typeof MemoryCreateRequestSchema>;

export const MemoryResponseSchema = z.object({
  memory: MemoryRecordSchema,
});
export type MemoryResponse = z.infer<typeof MemoryResponseSchema>;

export const MemoryListResponseSchema = z.object({
  count: z.number(),
  memories: z.array(MemoryRecordSchema),
});
export type MemoryListResponse = z.infer<typeof MemoryListResponseSchema>;

export const MemorySearchRequestSchema = z.object({
  query: z.string().min(1),
  scope_id: z.string().default("default").optional(),
  top_k: z.number().int().min(1).max(50).default(3).optional(),
  memory_type: MemoryTypeSchema.nullable().optional(),
  filter_metadata: z.record(z.string(), z.unknown()).nullable().optional(),
});
export type MemorySearchRequest = z.infer<typeof MemorySearchRequestSchema>;

export const MemorySearchItemSchema = z.object({
  memory: MemoryRecordSchema,
  score: z.number(),
  similarity: z.number(),
});
export type MemorySearchItem = z.infer<typeof MemorySearchItemSchema>;

export const MemorySearchResponseSchema = z.object({
  query: z.string(),
  scope_id: z.string(),
  count: z.number(),
  results: z.array(MemorySearchItemSchema),
});
export type MemorySearchResponse = z.infer<typeof MemorySearchResponseSchema>;

export const MemoryConsolidationResponseSchema = z.object({
  scope_id: z.string(),
  expired_deleted: z.number(),
  merged_count: z.number(),
  remaining_count: z.number(),
});
export type MemoryConsolidationResponse = z.infer<typeof MemoryConsolidationResponseSchema>;

export const MemoryStatsResponseSchema = z.object({
  total_memories: z.number(),
  memories_by_type: z.record(z.string(), z.number()),
  scope_counts: z.record(z.string(), z.number()),
  storage_backend: z.string(),
});
export type MemoryStatsResponse = z.infer<typeof MemoryStatsResponseSchema>;

export const MemoryDeleteResponseSchema = z.object({
  status: z.string(),
  memory_id: z.string(),
});
export type MemoryDeleteResponse = z.infer<typeof MemoryDeleteResponseSchema>;

// ---------------------------------------------------------------------------
// Capabilities: LLM Providers (`GET /api/v1/llm/providers`) & MCP (`GET /api/v1/mcp/*`)
// ---------------------------------------------------------------------------

export const ProviderDetailSchema = z.object({
  configured: z.boolean(),
  model: z.string().nullable().optional(),
});
export type ProviderDetail = z.infer<typeof ProviderDetailSchema>;

export const ProviderStatusResponseSchema = z.object({
  active_provider: z.string(),
  providers: z.record(z.string(), ProviderDetailSchema),
});
export type ProviderStatusResponse = z.infer<typeof ProviderStatusResponseSchema>;

export const MCPToolItemSchema = z.object({
  name: z.string(),
  description: z.string(),
  source: z.string().default("mcp"),
  server: z.string(),
  parameters: z.record(z.string(), z.unknown()).nullable().optional(),
});
export type MCPToolItem = z.infer<typeof MCPToolItemSchema>;

export const MCPServerInfoSchema = z.object({
  name: z.string(),
  status: z.string(),
  tools: z.array(MCPToolItemSchema).default([]),
});
export type MCPServerInfo = z.infer<typeof MCPServerInfoSchema>;

export const MCPToolsListResponseSchema = z.object({
  servers: z.array(MCPServerInfoSchema).default([]),
});
export type MCPToolsListResponse = z.infer<typeof MCPToolsListResponseSchema>;

export const MCPHealthResponseSchema = z.object({
  enabled: z.boolean(),
  servers: z.record(z.string(), z.string()).default({}),
});
export type MCPHealthResponse = z.infer<typeof MCPHealthResponseSchema>;

/** Matches backend DocumentLoader.SUPPORTED_EXTENSIONS & Settings.rag_max_file_size_bytes. */
export const KNOWLEDGE_UPLOAD_EXTENSIONS = [".txt", ".md", ".pdf", ".markdown", ".json", ".csv"] as const;
export const KNOWLEDGE_UPLOAD_MAX_BYTES = 10_000_000;
