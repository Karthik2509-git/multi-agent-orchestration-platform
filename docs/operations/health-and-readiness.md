# Health, Liveness & Self-Healing Readiness

The platform provides dual-tier health monitoring designed to integrate seamlessly with container orchestrators (such as Docker Compose, Kubernetes, and ECS).

---

## 1. Liveness vs. Readiness Probes

| Probe | Endpoint | Auth Policy | Purpose | Failure Consequence |
|---|---|---|---|---|
| **Liveness** | `GET /health` | Public (Exempt from JWT/OIDC) | Checks if the Python ASGI process is alive and processing HTTP events. | Orchestrator restarts the container process. |
| **Readiness** | `GET /api/v1/health` | Public (Exempt from JWT/OIDC) | Evaluates whether required runtime dependencies (PostgreSQL, ChromaDB stores, enabled MCP subsystem, and production LLM configuration) are ready. | Orchestrator routes traffic away from this instance (`503 Service Unavailable`) until healthy. |

---

## 2. Self-Healing PostgreSQL Readiness

In containerized environments, the application container frequently starts before the database container has finished its internal database creation and authentication initialization. A naive startup routine that fails permanently on the first connection failure forces unnecessary container crash-loops.

### Architectural Solution: Asynchronous Self-Healing
The platform implements an asynchronous, thread-safe, self-healing connection routine in `HealthService`:

```mermaid
sequenceDiagram
    autonumber
    participant Probe as Health Probe (GET /api/v1/health)
    participant Service as HealthService
    participant Lock as asyncio.Lock
    participant DB as PostgreSQL Database

    Probe->>Service: GET /api/v1/health
    Service->>Service: Check _global_pool
    alt Pool is None and DATABASE_URL is configured
        Service->>Lock: Acquire lock
        Service->>Service: Double-check pool is still None
        Service->>DB: Attempt init_checkpointer()
        alt DB Ready
            DB-->>Service: Connection established & pool created
            Service->>Lock: Release lock
            Service-->>Probe: 200 OK (database: connected)
        else DB Not Ready Yet
            DB-->>Service: Connection refused
            Service->>Service: Clean up partial resources
            Service->>Lock: Release lock
            Service-->>Probe: 503 Service Unavailable (database: disconnected)
        end
    else Pool already active
        Service->>DB: Ping active pool
        Service-->>Probe: 200 OK
    end
```

### Key Guarantees
1. **Concurrency Protection**: Protected by an `asyncio.Lock` with double-checked locking, preventing multiple concurrent readiness probes from spawning redundant connection pools.
2. **Resource Cleanup**: Partial connection resources are cleanly closed on connection failure.
3. **Zero Restart Recovery**: Once PostgreSQL completes initialization, the subsequent readiness probe automatically succeeds, transitioning the service from `503 Service Unavailable` to `200 OK` without manual intervention or process restarts.

---

## 3. Subsystem Health Checks

`GET /api/v1/health` returns `HealthResponse` (`status`, `app_name`, `version`, `environment`, `dependencies`, `timestamp`) and inspects:

1. **`checkpointer`** (PostgreSQL / Working Memory):
   - `"connected"`: Active `AsyncConnectionPool` responding to `SELECT 1;`.
   - `"in_memory"`: Operating with `MemorySaver` (`CHECKPOINT_BACKEND=memory`).
   - `"disconnected"`: `CHECKPOINT_BACKEND=postgres` configured, but PostgreSQL connection failed (returns `503 Service Unavailable`).
2. **`vector_store`** (RAG ChromaDB Persistence):
   - `"ready"`: Configured `RAG_PERSIST_DIRECTORY` exists and supports writes.
   - `"ephemeral"`: Operating without a persistence directory.
   - `"disabled"`: `RAG_ENABLED=false`.
   - `"unhealthy"`: Directory creation or write check failed (returns `503 Service Unavailable`).
3. **`memory_store`** (Long-Term Memory ChromaDB Persistence):
   - `"ready"` / `"ephemeral"` / `"disabled"` / `"unhealthy"` for `MEMORY_PERSIST_DIRECTORY` (returns `503 Service Unavailable` when unhealthy).
4. **`llm_provider`** (Active LLM Provider Configuration):
   - `"ready (mock)"` when `LLM_PROVIDER=mock`.
   - `"configured (<provider>)"` when the active provider API key (`OPENROUTER_API_KEY`, `GEMINI_API_KEY` / `GOOGLE_API_KEY`, `GROQ_API_KEY`, `OPENAI_API_KEY`) is configured.
   - `"configured (<provider>)"` when the active provider API key (`OPENROUTER_API_KEY`, `GEMINI_API_KEY` / `GOOGLE_API_KEY`, `GROQ_API_KEY`, `OPENAI_API_KEY`) is configured. *(Note: `GeminiLLMProvider` and `/api/v1/llm/providers` require `GEMINI_API_KEY`; setting only `GOOGLE_API_KEY` passes readiness here but raises `ValueError` on execution.)*
   - `"unconfigured (<provider>)"` when the active provider lacks a configured key; returns `503 Service Unavailable` when `APP_ENV=production`.
5. **`mcp`** (MCP Subsystem Health):
   - `"disabled"` when `MCP_ENABLED=false`.
   - `"connected"` when `MCP_ENABLED=true` and all registered MCP servers are connected.
   - `"uninitialized"`, `"degraded"`, or `"disconnected"` when `MCP_ENABLED=true` and the subsystem is not healthy (returns `503 Service Unavailable`).
6. **`redis`**:
   - `"non_critical"`: Redis 7 backs shared JWT revocation and distributed rate limiting (`RedisSecurityStore` when `SECURITY_STORAGE_BACKEND=auto|redis`), while `/api/v1/health` reports `"redis": "non_critical"` and outage fail-open/fail-closed behavior is governed by `REVOCATION_FAIL_CLOSED` and `RATE_LIMIT_FAIL_CLOSED`.

---

## 4. Observability: Distributed Tracing, Metrics & Structured Logging

The platform instruments execution using OpenTelemetry (`src/app/observability/`):

- **Correlation & Structured Logs (`src/app/core/logging.py`, `src/app/main.py`)**:
  - HTTP middleware binds `X-Execution-ID` (propagated or generated UUID4) and active OpenTelemetry `X-Trace-ID` response headers, and attaches `trace_id` and `execution_id` onto every log line.
  - `CorrelationAndRedactionFilter` and `SanitizingFormatter` automatically scrub Bearer JWTs, raw `eyJ...` tokens, API keys, authorization/cookie headers, and database URL passwords from logs and formatted exception tracebacks.
- **Span Hierarchy (`src/app/observability/spans.py`)**:
  - Multi-agent runs: HTTP root -> `orchestration.run` -> `supervisor.decide_route`, `agent.execute` (`research`/`data`/`code`/`final`), `llm.call`, `tool.execute` (native/MCP), `rag.retrieve`, `memory.retrieve`, `hitl.interrupt`, `final.synthesis`.
  - Single-agent runs: HTTP root -> `agent.task` -> `llm.call` & `tool.execute`.
  - RAG queries & replays: `rag.query` -> `rag.retrieve` + `llm.call`; `replay.run` -> `orchestration.run`.
  - `asyncio.CancelledError` and LangGraph node cancellations (`NodeCancelledError`) mark spans with error status (`error.type=CancelledError`, `cancelled=true`) and record cancellation metrics.
- **Bounded-Cardinality Metrics (`src/app/observability/metrics.py`)**:
  - Orchestration: `orchestration_requests`, `orchestration_failures`, `orchestration_duration` (`status`, `error_category`)
  - Agents: `agent_executions`, `agent_failures`, `agent_duration` (`agent_name`, `status`, `error_category`)
  - LLM: `llm_calls`, `llm_tokens` (recorded only when provider returns non-zero counts; never fabricated), `llm_latency`, `llm_cost_estimated`
  - Tools: `tool_calls`, `tool_failures` (including `timeout`, `authorization_error`, `budget_exceeded`, `tool_disabled`, `validation_error`), `tool_latency`
  - RAG, Memory & HITL: `rag_retrievals`, `rag_retrieval_latency`, `rag_chunks_retrieved` (`strategy`: `rrf`/`weighted`/`semantic`/`bm25`/`hybrid`/`dense`/`sparse`), `memory_searches`, `memory_hits`, `hitl_escalations`, `hitl_decisions`, `hitl_approval_latency`
  - Security Hardening: `auth_revocation_checks` (`outcome`), `api_rate_limit_decisions` (`tier`, `outcome`), `security_storage_errors` (`backend`, `operation`)
  - High-cardinality keys (`user_id`, `thread_id`, `execution_id`, `trace_id`, raw prompts) are strictly excluded from metric attributes.
- **Lifecycle & Operational Limitations (`src/app/observability/telemetry.py`)**:
  - `_DelegatingSpanProcessor` + `_SafeSpanExporter` prevent duplicate initialization for identical settings, flush spans cleanly on graceful shutdown, support repeated startup/shutdown cycles without losing HTTP root span linking, and isolate exporter exceptions so telemetry errors never crash requests.
  - Default exporters (`TELEMETRY_EXPORTER=memory|console|none`) run in-process for verification and stdout logging; no external OTLP collector or Prometheus scrape endpoint is enabled by default.
