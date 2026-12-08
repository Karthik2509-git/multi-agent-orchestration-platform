# REST API Reference

**Base URL:** `/` (root liveness) and `/api/v1` (versioned API)
**Interactive OpenAPI:** `/openapi.json` (plus `/docs` and `/redoc` when `APP_ENV != "production"` or `DEBUG=true`)
**Total Surface:** 22 unique URI paths, 25 HTTP operations.
**Correlation Headers:** All responses include `X-Execution-ID` and (when tracing is active) `X-Trace-ID`.

---

## 1. Authentication, RBAC & Ownership Rules

- **Inbound Auth (`AUTH_MODE=jwt | oidc | dev`):**
  - Protected `/api/v1/*` routes (except `/api/v1/health`) require `Authorization: Bearer <token>` or an HTTPOnly cookie (`AUTH_COOKIE_NAME`, default `orch_access_token`) unless explicit dev mode (`AUTH_MODE=dev` + `AUTH_DEV_BYPASS_ENABLED=true`, forbidden in `APP_ENV=production`) is enabled.
  - Missing/invalid/expired/revoked tokens, bad `iss`/`aud`, unknown `kid`, or `alg=none` return **`401 Unauthorized`**.
  - Missing RBAC permission or cross-user/cross-tenant resource access returns **`403 Forbidden`** (or **`404 Not Found`** where store lookups filter by caller `owner_id`/`tenant_id`).
  - Rate-limited requests return **`429 Too Many Requests`** with `Retry-After`, `X-RateLimit-Limit`, `X-RateLimit-Remaining`, and `X-RateLimit-Reset` headers (and allowed `/api/v1/*` responses expose `X-RateLimit-*` remaining quota; fail-closed rate-limiter storage outages return **`503 Service Unavailable`** with `Retry-After`).
- **Token Revocation Endpoint:**
  - `POST /api/v1/auth/revoke` (Authenticated): Revokes the caller's active bearer/cookie token (stored as SHA-256 digest until `exp`), or allows `Admin` callers to revoke an explicit `{ "jti", "issuer", "exp" }` (`422` on blank `jti`, defaulting omitted `issuer` to the active configured issuer, `403` for non-admin explicit `jti`, `401` on already-revoked replay, `503` if storage write fails).
- **Roles (`Admin` vs `Operator`):**
  - `Admin`: Full access across all 18 `Permission` values (`agent:run`, `orchestration:run`, `orchestration:replay`, `thread:read`, `knowledge:*`, `memory:*`, `hitl:*`, `mcp:*`, `system:read`, `tool:sensitive`).
  - `Operator`: `agent:run`, `orchestration:run`, `thread:read`, `knowledge:read`, `memory:read`, `memory:write`, `memory:delete`, `hitl:inspect`, `hitl:decide`, `mcp:read`, `system:read`.

---

## 2. Health & Readiness Endpoints

*(Note: `/ready` is **not** implemented in this platform and returns `404`; container/ALB readiness probes must target `/api/v1/health`.)*

| Method | Path | Auth | Purpose | Response Schema & Status Codes |
|---|---|---|---|---|
| `GET` | `/health` | Public (Exempt) | Process liveness probe | `200 OK` → `HealthResponse` (`status="healthy"`, `dependencies={}`) |
| `GET` | `/api/v1/health` | Public (Exempt) | Dependency readiness & self-healing Postgres check | `200 OK` (`healthy`) or `503 Service Unavailable` (`unhealthy`) → `HealthResponse` with `dependencies` (`checkpointer`, `vector_store`, `memory_store`, `llm_provider`, `mcp`, `redis="non_critical"`) |

---

## 3. Agent & Orchestration Endpoints

### `POST /api/v1/agent/run`
- **Permission:** `agent:run` (`Admin`, `Operator`)
- **Purpose:** Execute single `ToolCallingAgent` loop with run-scoped `ToolExecutionContext` budgets, timeouts, and caller `resource_filter`.
- **Request (`AgentRunRequest`):** `{ "task": str (1..2000 chars) }`
- **Response (`200 OK`, `AgentRunResponse`):** `{ "task", "answer", "tool_calls": [ToolCallSummary], "model", "status" ("completed"|"max_iterations_reached"|"error"), "execution_time_seconds" }`
- **Errors:** `401`, `403`, `422`, `503` (provider config error), `500` (sanitized).

### `POST /api/v1/orchestration/run`
- **Permission:** `orchestration:run` (`Admin`, `Operator`)
- **Ownership:** Registers thread ownership on new `thread_id`; verifies caller owns existing `thread_id` (`403` on mismatch).
- **Request (`OrchestrationRunRequest`):** `{ "task": str, "thread_id": str | null, "scope_id": str ("default"), "require_human_review": bool (false) }`
- **Response (`200 OK`, `OrchestrationRunResponse`):** `{ "task", "answer", "thread_id", "agents_used": [str], "status" ("completed"|"interrupted"|"error"), "execution_time_seconds", "memories_used": [...], "pending_approval": dict | null, "metadata": dict | null }`
- **Errors:** `401`, `403`, `422`, `503`, `500` (sanitized).

### `POST /api/v1/orchestration/replay`
- **Permission:** `orchestration:replay` (`Admin` only)
- **Ownership:** Verifies caller owns `source_thread_id` (or `Admin`). Registers ownership for the new `replay_thread_id`.
- **Request (`ReplayRequest`):** `{ "source_thread_id": str, "modifications": dict }`
- **Response (`200 OK`, `ReplayResult`):** Contains `success`, `replay_thread_id`, `final_answer`, `agents_used`, `error`, `error_category`.
- **Errors:** `401`, `403`, `404` (`source_not_found`), `422`, `500` (sanitized).

---

## 4. Human-in-the-Loop (HITL) Endpoints

### `GET /api/v1/hitl/pending/{thread_id}`
- **Permission:** `hitl:inspect` (`Admin`, `Operator`)
- **Ownership:** Rejects non-owner/foreign tenant (`403`).
- **Response (`200 OK`, `PendingApprovalResponse`):** `{ "thread_id", "has_pending_approval": bool, "request": HITLRequest | null }`
- **Errors:** `401`, `403`.

### `POST /api/v1/hitl/resume/{thread_id}`
- **Permission:** `hitl:decide` (`Admin`, `Operator`), plus `hitl:takeover` (`Admin` only) when `decision == "take_over"`.
- **Ownership:** Rejects non-owner/foreign tenant (`403`).
- **Request (`ResumeTaskRequest`):** `{ "decision": "approve"|"reject"|"modify"|"take_over", "feedback": str | null, "modified_action": dict | null, "override_output": str | null, "interrupt_id": str | null }`
- **Response (`200 OK`, `ResumeTaskResponse`):** `{ "thread_id", "status", "answer", "agents_used", "execution_time_seconds", "pending_approval", "metadata" }`
- **Errors:** `401`, `403`, `404` (`HITLThreadNotFoundError`), `409` (`HITLNoPendingApprovalError` or mismatched `interrupt_id`), `503`, `500`.

---

## 5. Knowledge & RAG Endpoints

| Method | Path | Permission | Ownership / Scoping | Request / Response & Errors |
|---|---|---|---|---|
| `POST` | `/api/v1/knowledge/documents` | `knowledge:write` (`Admin`) | Stamps `owner_id` & `tenant_id`; registers owner | Req: `DocumentIngestTextRequest` (`content`, `filename="document.txt"`, `metadata`) → `201` `DocumentIngestResponse`; `400`, `500` |
| `POST` | `/api/v1/knowledge/documents/upload` | `knowledge:write` (`Admin`) | Stamps `owner_id` & `tenant_id`; bounded 64 KB stream | Multipart `file` (`.txt`, `.md`, `.pdf` + `%PDF-` check) → `201` `DocumentIngestResponse`; `400`, `413` (> `RAG_MAX_FILE_SIZE_BYTES`), `500` |
| `GET` | `/api/v1/knowledge/documents` | `knowledge:read` (`Admin`, `Operator`) | Filters by `tenant_id` (non-dev) and `owner_id` (non-Admin) | `200` `DocumentListResponse` (`documents`, `total`) |
| `DELETE` | `/api/v1/knowledge/documents/{document_id}` | `knowledge:delete` (`Admin`) | Checks `OwnershipService` & chunk metadata (`403` on foreign) | `200` `DocumentDeleteResponse` (`document_id`, `chunks_deleted`, `message`); `403`, `404` |
| `POST` | `/api/v1/knowledge/search` | `knowledge:read` (`Admin`, `Operator`) | Applies tenant/owner `filter_metadata` | Req: `KnowledgeSearchRequest` (`query`, `top_k=5`, `strategy="rrf"|"weighted"|"semantic"|"bm25"`, `filter_metadata`) → `200` `KnowledgeSearchResponse`; `400`, `500` |
| `POST` | `/api/v1/knowledge/query` | `knowledge:read` (`Admin`, `Operator`) | Applies tenant/owner `filter_metadata` | Req: `KnowledgeQueryRequest` (`query`, `top_k`, `filter_metadata`, `system_prompt`) → `200` `KnowledgeQueryResponse` (answer + citations); `400`, `500` |
| `GET` | `/api/v1/knowledge/stats` | `knowledge:read` (`Admin`, `Operator`) | Recomputes scoped counts for non-Admin/non-dev callers | `200` `KnowledgeStatsResponse` |

---

## 6. Long-Term Memory Endpoints

| Method | Path | Permission | Ownership / Scoping | Request / Response & Errors |
|---|---|---|---|---|
| `POST` | `/api/v1/memory` | `memory:write` (`Admin`, `Operator`) | Stamps caller `owner_id` & `tenant_id` | Req: `MemoryCreateRequest` (`content`, `scope_id="default"`, `memory_type="domain_fact"`, `importance=0.5`, `expires_at`, `source_task_id`, `metadata`) → `201` `MemoryResponse`; `400`, `500` |
| `GET` | `/api/v1/memory` | `memory:read` (`Admin`, `Operator`) | Filters by `owner_id` (non-Admin) & `tenant_id` (non-dev) | Query: `scope_id`, `memory_type`, `limit=50 (1..200)`, `offset=0` → `200` `MemoryListResponse` |
| `GET` | `/api/v1/memory/stats` | `memory:read` (`Admin`, `Operator`) | Scoped stats for caller | Query: `scope_id` → `200` `MemoryStatsResponse` |
| `GET` | `/api/v1/memory/{memory_id}` | `memory:read` (`Admin`, `Operator`) | `verify_resource_access` (`403` foreign) | Query: `scope_id` → `200` `MemoryResponse`; `403`, `404` |
| `DELETE` | `/api/v1/memory/{memory_id}` | `memory:delete` (`Admin`, `Operator`) | `verify_resource_access` (`403` foreign) | Query: `scope_id` → `200` `{"status": "deleted", "memory_id": ...}`; `403`, `404` |
| `POST` | `/api/v1/memory/search` | `memory:read` (`Admin`, `Operator`) | Scoped `filter_metadata` | Req: `MemorySearchRequest` (`query`, `scope_id="default"`, `top_k=3`, `memory_type`, `filter_metadata`) → `200` `MemorySearchResponse` |
| `POST` | `/api/v1/memory/consolidate` | `memory:consolidate` (`Admin`) | Scope-wide deduplication & TTL purge | Query: `scope_id="default"` → `200` `MemoryConsolidationResponse` |

---

## 7. MCP & LLM Provider Endpoints

| Method | Path | Permission | Purpose & Response |
|---|---|---|---|
| `GET` | `/api/v1/mcp/health` | `mcp:read` (`Admin`, `Operator`) | `200` `MCPHealthResponse` (`enabled`, `servers` map) |
| `GET` | `/api/v1/mcp/tools` | `mcp:read` (`Admin`, `Operator`) | `200` `MCPToolsListResponse` (approved tools grouped by server) |
| `GET` | `/api/v1/llm/providers` | `system:read` (`Admin`, `Operator`) | `200` `ProviderStatusResponse` (`active_provider`, `providers` boolean `configured` + `model` — secrets never returned) |
