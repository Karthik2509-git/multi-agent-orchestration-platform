# System Architecture

This document reconstructs the **actual implemented architecture** of the Multi-Agent AI Orchestration Platform directly from `src/app/`, `Dockerfile`, `docker-compose.yml`, and `docker-compose.prod.yml`. Verification statuses reflect observed test and runtime evidence across Phases A–I.1.

---

## 1. Application Architecture

### 1.1 FastAPI Application & Middleware
- **Responsibility:** Exposes the async REST API, validates startup production security gates (`validate_production_startup()`), manages lifespan startup/shutdown (logging, telemetry, checkpointer pool, MCP subsystem), instruments HTTP requests with OpenTelemetry, enforces CORS, and binds `X-Execution-ID` / `X-Trace-ID` correlation context.
- **Implementation Location:** [src/app/main.py](../../src/app/main.py), [src/app/api/v1/api.py](../../src/app/api/v1/api.py)
- **Communication:** Routes inbound HTTP calls from `/api/v1/*` to endpoint handlers and `/health` directly to `get_health_status()`.
- **Dependencies:** `FastAPI`, `FastAPIInstrumentor`, `Settings`, `TelemetryManager`, `working_memory`, `MCPService`.
- **Failure Behavior:** Fails startup (`RuntimeError`/`ValueError`) in `APP_ENV=production` if auth/CORS/DB settings violate security gates. Logs non-fatal startup warnings if checkpointer init is deferred; `/api/v1/health` reports `503 Service Unavailable`.
- **Verification Status:** `Verified` (unit/API/E2E tests + live Uvicorn HTTP runs in Phase I).

### 1.2 API Routers & Endpoints
- **Responsibility:** Exposes 22 unique URI paths (25 HTTP operations) across 9 domains: `Health` (`/health`, `/api/v1/health`), `Auth` (`/revoke`), `Agent`, `Orchestration` (`/run`, `/replay`), `HITL`, `Knowledge`, `Memory`, `MCP`, and `LLM`.
- **Implementation Location:** `src/app/api/v1/endpoints/{agent,auth,health,hitl,knowledge,llm,mcp,memory,orchestration}.py`
- **Communication:** Validates Pydantic v2 schemas, enforces RBAC/ownership via `src/app/auth/`, and delegates to `services/`, `rag/`, `memory/`, `hitl/`, and `replay/`.
- **Dependencies:** `src/app/models/schemas/*`, `src/app/auth/*`.
- **Failure Behavior:** Validation errors return `400`/`413`/`422`; auth/RBAC/ownership errors return `401`/`403`; unhandled exceptions log full diagnostics server-side and return sanitized `500` JSON messages.
- **Verification Status:** `Verified` (unit, API, E2E, and live Uvicorn HTTP tests).

### 1.3 Authentication, RBAC & Resource Ownership
- **Responsibility:** Fail-closed request authentication (`jwt` | `oidc` | `dev` with explicit opt-in), SHA-256 `jti` access-token revocation (`TokenRevocationService`), tiered API rate limiting (`RateLimiterService` with trusted-proxy IP extraction, HTTP `429` + `Retry-After`/`X-RateLimit-*` headers, and fail-closed `503` outage handling), `Admin`/`Operator` RBAC across 18 `Permission` values, and per-user/per-tenant ownership isolation on threads, replay, HITL, documents, and memories. Supports `Authorization: Bearer` and HTTPOnly BFF cookies (`AUTH_COOKIE_NAME`).
- **Implementation Location:** `src/app/auth/{models,providers,dependencies,ownership,revocation}.py`, `src/app/security/{storage,rate_limit}.py`, `src/app/api/v1/endpoints/auth.py`
- **Communication:** `bind_correlation_context` middleware charges `ip` rate limits for unauthenticated requests and applies an outer `ip_shield` ceiling for requests carrying credentials; `get_current_user` validates JWT/OIDC tokens (caching validators with full security-policy keys), checks revocation (`REVOCATION_FAIL_CLOSED`), charges failed-auth attempts against `ip`, and charges valid callers against `user` (`RATE_LIMIT_ADMIN_MULTIPLIER`). `SecurityStorageBackend` routes to `RedisSecurityStore` (async RESP2 TCP over `redis://` or TLS `rediss://` with strict RESP parsing), `PostgresSecurityStore` (single-statement indexed SQL + amortized cleanup), or `InMemorySecurityStore` (forbidden in `APP_ENV=production`).
- **Dependencies:** `PyJWT[crypto]`, `httpx` (OIDC discovery & JWKS), `psycopg` (Postgres ownership/security backend), `asyncio` RESP2 TCP (Redis 7).
- **Failure Behavior:** Rejects `alg=none`, invalid signatures, expired/revoked tokens, unknown `kid`, or fail-closed revocation storage errors (`401`), missing permissions/foreign resources (`403`/`404`), quota exhaustion (`429`), and revocation-write or fail-closed limiter outages (`503`).
- **Verification Status:** `Partially verified` (Phase K + K.1 adversarial unit/API/concurrency/failure-injection suite, local ephemeral RS256 OIDC/JWKS rotation, trusted-proxy XFF extraction, strict single-statement SQL pool double, and local asyncio RESP2 failure/multi-instance doubles `Verified`; live Redis 7 server, live PostgreSQL 16 SQL, and external staging IdP remain unverified per `OVR-02`/`OVR-04`/`OVR-05`/`OVR-06`/`OVR-08`).

### 1.4 Agents & Supervisor Routing
- **Responsibility:**
  - `SupervisorAgent`: Evaluates `task`, `step_count`, and `agent_results` to output validated JSON `RouteDecision` (`research | data | code | final`), defaulting defensively to `final` on parse failure.
  - `ResearchAgent`: Inspects allowed URLs in task text and executes registered tools (`knowledge_search`, `http_get`, etc.) from `self.registry`.
  - `DataAgent`: Performs quantitative analysis and invokes registered tools (`calculator`, etc.).
  - `CodeAgent`: Static code generation/analysis (never executes shell commands or arbitrary code); can invoke safe tools exposed via `self.registry` (e.g., `mcp.local.*`).
  - `FinalAgent`: Synthesizes specialist findings and optional human reviewer feedback/modifications into `final_answer`.
  - `ToolCallingAgent`: Standalone single-agent iterative tool-calling loop for `/api/v1/agent/run`.
- **Implementation Location:** `src/app/agents/{base,supervisor,research_agent,data_agent,code_agent,final_agent,tool_calling_agent}.py`
- **Communication:** Invoked by LangGraph orchestration nodes or `agent_service.py`; calls `LLMProvider.generate()` and `ToolRegistry.execute()`.
- **Dependencies:** `LLMProvider`, `ToolRegistry`, `ToolExecutionContext`.
- **Failure Behavior:** Specialist errors are captured into `AgentResult(status="error")` and recorded in metrics/spans; `ToolCallingAgent` returns sanitized error states without crashing the worker.
- **Verification Status:** `Verified` with `MockLLMProvider` across unit, E2E, and live Uvicorn tests; live paid LLM provider behavior unverified (`OVR-09`).

### 1.5 LangGraph Multi-Agent Orchestration
- **Responsibility:** Compiles a stateful `StateGraph(OrchestrationState)` connecting `memory_retrieval -> supervisor <-> {research, data, code} -> approval_gate (HITL) -> final -> memory_storage`. Enforces `MAX_ORCHESTRATION_STEPS = 8`.
- **Implementation Location:** `src/app/orchestration/{graph,state}.py`, [src/app/services/orchestration_service.py](../../src/app/services/orchestration_service.py)
- **Communication:** Persists checkpoints via `BaseCheckpointSaver`, retrieves/stores semantic memories via `MemoryService`, runs tools via `build_default_tool_registry()`, and propagates `ToolExecutionContext` (budgets + caller `resource_filter`).
- **Dependencies:** `langgraph`, `MemoryService`, `EscalationPolicy`, `ToolRegistry`, `working_memory`.
- **Failure Behavior:** Handles `GraphInterrupt` cleanly as `status="interrupted"` for HITL; records `asyncio.CancelledError` / `NodeCancelledError` on spans/metrics; surfaces sanitized `status="error"` on internal failure.
- **Verification Status:** `Verified` offline with `MemorySaver` & `MockLLMProvider`; live PostgreSQL `AsyncPostgresSaver` unverified (`OVR-02`).

### 1.6 Tool Registry, Guardrails & Execution Context
- **Responsibility:** Registers `BaseTool` implementations (`calculator`, `http_get`, `knowledge_search`, MCP adapters), validates schemas (`additionalProperties` strict when `properties` declared), enforces input/output byte limits (`ToolGuardrails`), per-run call ceilings (`max_tool_calls_per_run`), consecutive failure circuit-breaking (`tool_failure_disable_threshold`), RBAC tool permissions (`mcp:execute`, `tool:sensitive`), and generic `asyncio.wait_for` execution timeouts (`tool_execution_timeout`).
- **Implementation Location:** `src/app/tools/{base,registry,guardrails,execution_context,calculator,http_tool,knowledge_search}.py`, [src/app/services/agent_service.py](../../src/app/services/agent_service.py)
- **Communication:** Called by `ToolCallingAgent`, `ResearchAgent`, `DataAgent`, and `CodeAgent`; `SafeHTTPGetTool` offloads `socket.getaddrinfo` via `asyncio.to_thread`, rejects private/loopback/link-local/reserved/IPv4-mapped IPv6 targets, and pins `httpx.AsyncClient` to the resolved IP with explicit `Host` & `sni_hostname`.
- **Dependencies:** `httpx`, `ast`, `ipaddress`, `RAGService`, `MCPService`.
- **Failure Behavior:** Returns structured `ToolResult(success=False, error=...)` on timeout, SSRF violation, guardrail violation, or permission denial without raising unhandled exceptions into agent loops.
- **Verification Status:** `Verified` in security, unit, E2E, and Phase H failure/SSRF tests.

### 1.7 MCP Client, Adapters & Local Server
- **Responsibility:** Connects to configured MCP servers (currently the in-process FastMCP `local` server exposing `calculator` and `text_stats`), discovers schemas, filters against `MCP_ALLOWED_TOOLS`, and adapts them into `BaseTool` (`MCPToolAdapter`).
- **Implementation Location:** `src/app/mcp/{client,registry,adapters,models}.py`, `src/app/mcp/servers/local_tools.py`, [src/app/services/mcp_service.py](../../src/app/services/mcp_service.py)
- **Communication:** `MCPService` initializes `MCPClient` during FastAPI lifespan (`MCP_ENABLED=true`), registers approved adapters into `ToolRegistry` (`mcp.<server>.<tool>`), and `MCPClient.call_tool()` auto-reconnects if closed.
- **Dependencies:** `mcp` SDK, `CalculatorTool._eval_node` (shared AST safety guards).
- **Failure Behavior:** Failed discovery/calls return `ToolResult(success=False)` and mark `/api/v1/health` `mcp` dependency `"degraded"`/`"disconnected"` (`503`).
- **Verification Status:** `Verified` for in-process `local` MCP server (`unit`, `e2e`, live Uvicorn, and Phase H benchmarks). External stdio/SSE MCP servers are not configured.

### 1.8 Human-in-the-Loop (HITL) & Time-Travel Replay
- **Responsibility:**
  - `HITLService`: Evaluates `EscalationPolicy` (`HITL_ENABLED`, `HITL_CONFIDENCE_THRESHOLD`, `HITL_MAX_SPECIALIST_RETRIES`), pauses graph execution via LangGraph `interrupt()`, inspects pending interrupts, and resumes threads with `approve | reject | modify | take_over` (`Command(resume=...)`) with `interrupt_id` matching and `404`/`409` guards against missing or duplicate resumes.
  - `ReplayService`: Forks an existing checkpointed thread state, applies validated state modifications (`task`, `metadata`, `agent_results`, `next_agent`), and executes a new isolated `replay_thread_id` using `build_default_tool_registry(settings)` and caller permissions.
- **Implementation Location:** `src/app/hitl/{models,policies,service}.py`, `src/app/replay/{models,service}.py`
- **Communication:** Reads/updates graph state through LangGraph `checkpointer` and enforces thread ownership via `OwnershipService`.
- **Dependencies:** `langgraph` checkpointing, `OwnershipService`, `LLMProvider`.
- **Failure Behavior:** Missing thread raises `404`; non-pending/already-resumed thread raises `409`; unauthorized caller raises `403`.
- **Verification Status:** `Verified` with `MemorySaver` in unit, API, and E2E tests; live PostgreSQL checkpoint persistence unverified (`OVR-02`).

### 1.9 Knowledge Ingestion & Hybrid RAG
- **Responsibility:** Validates/sanitizes uploads (`.txt`, `.md`, `.pdf` via `64 KB` bounded streaming and `%PDF-` header check), chunks text (`RecursiveChunker`), embeds via `MockEmbeddingProvider`, `LocalEmbeddingProvider` (`all-MiniLM-L6-v2` ONNX), or OpenAI, stores in `ChromaVectorStore`, and retrieves via dense vector, BM25, or Reciprocal Rank Fusion (`HybridRetriever`).
- **Implementation Location:** `src/app/rag/{ingestion,chunking,embeddings,vector_store,chroma_store,hybrid_retriever,models,service}.py`
- **Communication:** Exposed via `/api/v1/knowledge/*` and `KnowledgeSearchTool` (with `ContextVar` tenant/owner filtering during orchestration).
- **Dependencies:** `chromadb`, `pypdf`, `onnxruntime` (via Chroma `DefaultEmbeddingFunction`).
- **Failure Behavior:** Rejects oversized uploads (`413`), unsupported formats/corrupt PDFs (`400`), and unwritable Chroma dirs on readiness (`503`).
- **Verification Status:** `Verified` on local disk ChromaDB (`PersistentClient` restart tests + Phase H scaling benchmarks). Note `HybridRetriever` rebuilds BM25 from stored chunks per query (`OVR-12`).

### 1.10 Long-Term Semantic Memory & Working Memory
- **Responsibility:**
  - Long-Term Memory: Extracts/stores typed memories (`episodic`, `semantic`, `procedural`, `preference`) in `ChromaMemoryStore`, retrieves via composite scoring (similarity, importance, recency), and consolidates duplicates (`MEMORY_CONSOLIDATION_THRESHOLD=0.90`) + expired TTLs.
  - Working Memory: Manages LangGraph checkpoint backend (`AsyncPostgresSaver` + `AsyncConnectionPool` when `CHECKPOINT_BACKEND=postgres`, or `MemorySaver` when `memory`).
- **Implementation Location:** `src/app/memory/{models,interfaces,extraction,retrieval,consolidation,service,working_memory}.py`, `src/app/memory/stores/chroma_memory_store.py`
- **Communication:** `MemoryService` runs before (`memory_retrieval`) and after (`memory_storage`) orchestration, scoped by `scope_id`, `tenant_id`, and `owner_id`. `working_memory.py` normalizes Postgres DSNs and uses loop-aware `asyncio.Lock` double-checked locking.
- **Dependencies:** `chromadb`, `psycopg[binary,pool]`, `langgraph-checkpoint-postgres`.
- **Failure Behavior:** Unreachable Postgres returns `503` on `/api/v1/health` and self-heals on subsequent probes once Postgres recovers.
- **Verification Status:** Chroma memory `Verified` across process restarts; Postgres checkpointer `Partially verified` via mocks/degraded probes (`OVR-02`, `OVR-03`).

### 1.11 Observability & Structured Logging
- **Responsibility:** Manages OpenTelemetry `TracerProvider` and `MeterProvider` (`TelemetryManager` with `_DelegatingSpanProcessor` & `_SafeSpanExporter`), bounded-cardinality metrics (`src/app/observability/metrics.py`), correlation headers (`X-Execution-ID`, `X-Trace-ID`), and regex redaction (`CorrelationAndRedactionFilter` + `SanitizingFormatter`) stripping Bearer JWTs, API keys, and DSN passwords from logs.
- **Implementation Location:** `src/app/observability/{telemetry,spans,metrics,redaction,cost}.py`, `src/app/core/logging.py`
- **Communication:** Emits spans across HTTP, `orchestration.run`, `agent.task`, `supervisor.decide_route`, `agent.execute`, `llm.call`, `tool.execute`, `rag.query`, `rag.retrieve`, `memory.retrieve`, and `hitl.interrupt`.
- **Dependencies:** `opentelemetry-sdk`, `opentelemetry-instrumentation-fastapi`.
- **Failure Behavior:** Exporter errors are caught by `_SafeSpanExporter` without failing API calls. External OTLP export is **`Not implemented`** (`TELEMETRY_EXPORTER` supports `memory | console | none` only).
- **Verification Status:** `Partially verified` (unit + live Uvicorn console spans & redaction `Verified`; OTLP collector export `Not implemented` per `OVR-07`).

---

## 2. Infrastructure Architecture

| Component | Responsibility & Implementation | Communication & Dependencies | Failure Behavior | Verification Status |
|---|---|---|---|---|
| **FastAPI Container (`backend`)** | Multi-stage `python:3.12-slim` image, non-root `appuser` (`UID/GID 10001`), pre-warmed ONNX cache (`PRELOAD_ONNX_MODEL=true`), Uvicorn with `STOPSIGNAL SIGTERM` & `--timeout-graceful-shutdown 30` ([Dockerfile](../../Dockerfile), [docker-compose.yml](../../docker-compose.yml)). | Listens on `:8000`; connects to `postgres:5432` over `orchestrator_net` and reads/writes `/app/data/{chroma,chroma_memory}`. | Healthcheck `curl -f http://localhost:8000/health`; Compose waits for healthy `postgres` & `redis` before start. | `Partially verified` (Compose YAML validated; live Docker build/run blocked by offline Docker Desktop `OVR-01`). |
| **PostgreSQL 16 (`postgres`)** | `postgres:16-alpine` service storing LangGraph `checkpoints` and auth `resource_ownership` SQL table. | Bound to `127.0.0.1:5432` in dev; `ports: !reset []` (internal network only) in `docker-compose.prod.yml`. Uses volume `postgres_data`. | `pg_isready` healthcheck; when offline, backend readiness returns `503` (`"checkpointer": "disconnected"`) and self-heals on recovery. | `Partially verified` (mocked pool & degraded `503` verified; live Postgres 16 unverified `OVR-02`). |
| **Redis 7 (`redis`)** | `redis:7-alpine` service provisioned in Compose (`127.0.0.1:6379` dev, internal only in prod, `redis_data` volume). | Healthchecked via `redis-cli ping`. Used as primary production shared backend (`RedisSecurityStore` async RESP2 TCP) for JWT revocation and distributed rate limiting (`SECURITY_STORAGE_BACKEND=auto\|redis`). | Unreachable Redis does **not** fail `/api/v1/health` readiness (`"redis": "non_critical"`); when unreachable, `REVOCATION_FAIL_CLOSED=true` rejects auth (`401`) while `RATE_LIMIT_FAIL_CLOSED` controls rate-limiter fallback. | `Unverified` against live Redis 7 server (tested via local asyncio RESP2 test server `OVR-08`). |
| **ChromaDB (Embedded)** | Persistent local vector/SQLite stores inside `backend` process (`RAG_PERSIST_DIRECTORY=/app/data/chroma`, `MEMORY_PERSIST_DIRECTORY=/app/data/chroma_memory`). | Backed by Docker volume `chroma_data:/app/data` (in containers) or `./data/*` locally. | Unwritable directory fails `/api/v1/health` (`503`, `"unhealthy"`). | `Verified` on local disk across process restarts; Docker volume remount unverified (`OVR-03`). |
| **Health & Readiness Probes** | `GET /health` (process liveness) & `GET /api/v1/health` (dependency readiness + self-healing Postgres pool init). Note: `/ready` is **not** implemented. | Publicly accessible (exempt from JWT/OIDC) for orchestrator probes. | Returns `200` when required subsystems pass; `503` if Postgres (`postgres` mode), Chroma, enabled MCP, or prod LLM key fails. | `Verified` on live Uvicorn HTTP (`Phase I`). |
| **Configuration & Secrets** | Typed `Settings` (`src/app/core/config.py`) validating DSN encoding, production auth/CORS/password strength, and tool/upload ceilings. | Loaded from process environment and `.env`. | Startup raises `ValueError`/`RuntimeError` in `APP_ENV=production` on unsafe defaults (`AUTH_MODE=dev`, weak keys/passwords, `CORS_ORIGINS=*`). | `Verified` in unit tests & live `APP_ENV=production` Uvicorn run. |
| **External LLM Providers** | Factory (`src/app/llm/factory.py`) supporting `openrouter`, `gemini`, `groq`, `openai`, and offline `mock`. | Outbound HTTPS via `openai` / `google-genai` / `httpx` SDKs. | Missing key raises `ValueError` → `503` on `/api/v1/health` (prod) and agent/orchestration endpoints. | `MockLLMProvider` `Verified`; live external API providers `Unverified` (`OVR-09`). |
