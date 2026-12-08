# Final Repository & Implementation Audit Report

**Audit Date:** 2026-11-26
**Branch:** `feature/final-verification-deployment-readiness` (branched from `main` at `d30aae1`)
**Scope:** Full read-only codebase, configuration, infrastructure, security, test, and documentation audit prior to cleanup and hardening (Phase A).

---

## 1. Executive Summary

The **Multi-Agent AI Orchestration Platform** has a well-structured modular architecture across `16` packages under `src/app/` and `57` test files under `tests/`. All **328 existing tests pass** offline (`328 passed in 81.95s` via `.venv\Scripts\python.exe -m pytest tests/ -q`), and `ruff check .` passes with zero lint errors.

However, the audit identified **18 concrete issues** across formatting, persistence reliability, security boundaries, orchestration/tool wiring, container hardening, and widespread documentation drift. None of the core subsystems require rewriting; all gaps can be addressed incrementally across Phases B–J.

### Baseline Verification Results (Observed at Audit Time)

| Check | Command | Observed Result | Notes |
|---|---|---|---|
| **Git Status** | `git status -u` | 2 unstaged modifications | `.env.example` (trailing `*`), `src/app/observability/spans.py` (leading blank line) |
| **Ruff Lint** | `ruff check .` | Passed (`0` errors) | Clean |
| **Ruff Format** | `ruff format --check .` | **Failed** (`1` file unformatted) | `src/app/observability/spans.py:1:1` (`191 files already formatted`) |
| **Pytest Suite** | `.venv\Scripts\python.exe -m pytest tests/ -q` | **328 passed** in `81.95s` | 0 failed, 0 skipped; required running outside sandbox because Windows App Control blocked `win32api.pyd` inside `.venv` |
| **Docker Runtime** | `docker info` / `docker compose version` | **Unavailable / Blocked** | Sandbox denied `C:\Users\KARTHIK V\.docker\config.json` and Docker engine pipe (`//./pipe/docker_engine`) |

---

## 2. Audit Findings

### High Severity

#### AUD-001: Unbounded Multipart Upload Read Before Size Validation (Memory Exhaustion / DoS) *(Resolved in Phase E)*
- **Severity:** High
- **Location:** `src/app/api/v1/endpoints/knowledge.py` (`upload_document_file`, lines 65–76)
- **Impact:** `await file.read()` reads the entire uploaded file into RAM before `RAGService.ingest_file()` -> `DocumentLoader.load_from_file()` checks `RAG_MAX_FILE_SIZE_BYTES` (`10,000,000` bytes). A large upload can exhaust container memory and crash the ASGI worker before validation runs.
- **Reproduction Steps:** Send `POST /api/v1/knowledge/documents/upload` with a multipart payload significantly larger than 10 MB; observe full buffering in memory prior to `ValueError` in `DocumentLoader.load_from_file()`.
- **Recommended Fix:** Stream `UploadFile` in bounded chunks (e.g., 64 KB) up to `settings.rag_max_file_size_bytes + 1` bytes, aborting immediately with HTTP `413 Content Too Large` (or `400` to preserve existing error status if required) once exceeded.
- **Verification Method:** Unit/API test streaming a payload larger than `rag_max_file_size_bytes` and asserting early rejection without reading past the limit.
- **Phase E Resolution:** Replaced unbounded `await file.read()` with `64 KB` chunked streaming read (`HTTP 413` on limit breach), pre-read filename/extension sanitization, and PDF `%PDF-` signature validation (`src/app/api/v1/endpoints/knowledge.py`, `src/app/rag/ingestion.py`). Verified in `tests/test_security_hardening.py`.

#### AUD-002: Missing Authentication and Authorization Layer Across All Endpoints *(Design Documented in Phase E)*
- **Severity:** High
- **Location:** `src/app/api/v1/api.py`, `src/app/main.py`
- **Impact:** All 21 URI paths (24 operations) — including `POST /api/v1/orchestration/run`, `POST /api/v1/orchestration/replay`, `POST /api/v1/hitl/resume/{thread_id}`, `DELETE /api/v1/knowledge/documents/{document_id}`, and `DELETE /api/v1/memory/{memory_id}` — are unauthenticated. Any reachable caller can invoke LLMs, approve/reject HITL gates, and read or delete persisted knowledge/memory.
- **Reproduction Steps:** Issue `POST /api/v1/memory` or `POST /api/v1/orchestration/run` without any `Authorization` or API-key header; the request is accepted with `201` / `200`.
- **Recommended Fix:** Keep core API contracts intact for local/dev mode, document clearly that authentication/RBAC is deferred or deployment-boundary-enforced (VPC/ALB/API Gateway), and optionally design a clean, non-superficial auth extension only if explicitly scoped for AWS deployment.
- **Verification Method:** Security review & explicit boundary documentation in `docs/security/security-review.md` and deployment architecture.
- **Phase E Resolution:** Documented recommended stateless JWT/OIDC + BFF HTTPOnly cookie architecture, `Admin`/`Operator` RBAC matrix, tenant/owner isolation for threads/documents/memories, and sensitive tool gating in `docs/security/security-review.md` without altering existing API contracts prior to architectural approval.

#### AUD-003: PostgreSQL URL Interpolation Fragility and Production Password Validator Bypass *(Resolved in Phase D)*
- **Severity:** High
- **Location:** `src/app/core/config.py` (lines 46–53, 212–236), `docker-compose.yml` (line 21), `src/app/memory/working_memory.py` (lines 63–66)
- **Impact:**
  1. `docker-compose.yml` interpolates raw `${POSTGRES_PASSWORD}` into `DATABASE_URL=postgresql+asyncpg://${POSTGRES_USER}:${POSTGRES_PASSWORD}@postgres:5432/...`. Passwords containing URL-reserved characters (`@`, `:`, `/`, `?`, `#`, `%`) corrupt DSN parsing.
  2. `Settings.validate_production_security()` inspects only `self.postgres_password`, NOT the password embedded inside `self.database_url`. Deploying with `APP_ENV=production` and a strong `POSTGRES_PASSWORD` while `DATABASE_URL` still holds `changeme_in_production` (or vice versa) bypasses the validator.
  3. `requirements.txt`, `pyproject.toml`, `config.py`, and `docker-compose.yml` use `postgresql+asyncpg://`, even though `asyncpg` is not installed (`psycopg[binary,pool]` is used) and `working_memory.py` manually strips `+asyncpg`.
- **Reproduction Steps:** Instantiate `Settings(app_env="production", postgres_password="Strong!Password1", database_url="postgresql+asyncpg://postgres:changeme_in_production@db:5432/app")` — validation passes despite insecure DSN credentials. Also pass `POSTGRES_PASSWORD="p@ss:1/2"` in Compose; `AsyncConnectionPool` fails to parse the DSN.
- **Recommended Fix:** Parse/validate `database_url` credentials in `validate_production_security()`, URL-encode credentials if building DSNs from `postgres_*` fields, and accept/normalize both `postgresql://` and `postgresql+asyncpg://` cleanly.
- **Verification Method:** Add unit tests in `tests/test_production_config.py` and `tests/test_working_memory.py` covering special characters in passwords and weak passwords inside `DATABASE_URL`.
- **Phase D Resolution:** Updated `Settings.build_postgres_dsn()` and `assemble_and_validate_database_and_security()` in `src/app/core/config.py` to percent-encode `postgres_user`/`postgres_password`/`postgres_db` when `DATABASE_URL` is omitted and validate passwords inside explicit `DATABASE_URL`s in production; added `normalize_postgres_dsn()` in `working_memory.py`; removed raw password interpolation from `docker-compose.yml`; added regression tests in `tests/test_persistence_reliability.py`.

#### AUD-004: Checkpointer Initialization Concurrency Race & Misleading `DATABASE_URL=""` Behavior *(Resolved in Phase D)*
- **Severity:** High
- **Location:** `src/app/memory/working_memory.py` (lines 29–43, 112–126), `src/app/main.py` (lines 39–42), `src/app/core/config.py` (line 191)
- **Impact:**
  1. `check_postgres_readiness()` guards `init_checkpointer()` with `_get_init_lock()`, but `get_checkpointer()` calls `init_checkpointer()` **without** acquiring `_get_init_lock()`. Concurrent cold-start requests can race inside `init_checkpointer()`, opening multiple `AsyncConnectionPool` instances and leaking the superseded pools.
  2. `CHECKPOINT_BACKEND` defaults to `"postgres"`. Setting `DATABASE_URL=""` (as documented in `README.md`, `setup.md`, and `configuration.md`) does **not** fall back to `MemorySaver`; `init_checkpointer()` raises `RuntimeError`, which `main.py` swallows during lifespan startup, causing subsequent `/api/v1/orchestration/run` and `/api/v1/hitl/*` calls to fail with HTTP 500.
- **Reproduction Steps:** Launch the app with `DATABASE_URL=""` and default `CHECKPOINT_BACKEND="postgres"`, then `POST /api/v1/orchestration/run`. Or call `asyncio.gather(get_checkpointer(settings), get_checkpointer(settings))` concurrently against Postgres when `_global_checkpointer` is `None`.
- **Recommended Fix:** Move double-checked locking with `_get_init_lock()` inside `init_checkpointer()` itself; align documentation (and/or behavior) so `CHECKPOINT_BACKEND=memory` vs `postgres` is explicit and unambiguous.
- **Verification Method:** Async concurrency test asserting `AsyncConnectionPool` is initialized once across concurrent `get_checkpointer()` calls.
- **Phase D Resolution:** Added loop-aware `_get_init_lock()` and double-checked locking inside `get_checkpointer()` (matching `check_postgres_readiness()` without deadlocking), plus closed-pool self-healing reset; verified with `test_concurrent_get_checkpointer_initializes_once` (and documentation alignment scheduled in Phase J).

#### AUD-005: Docker Runtime Unverified, UID Mismatch, Missing Resource/Graceful Shutdown Controls, & Lazy ONNX Download Risk *(Hardened in Phase C; Live Runtime Deferred)*
- **Severity:** High
- **Location:** `Dockerfile`, `docker-compose.yml`, `src/app/rag/embeddings.py` (lines 74–93)
- **Impact:**
  1. Live Docker build, Compose orchestration, and container recreation persistence have not been executed yet (deferred in Phase 8; sandbox currently blocks Docker socket/config).
  2. `Dockerfile` creates `appuser` via `useradd` without `-u 10001`, whereas `docs/operations/deployment.md`, `docs/operations/troubleshooting.md`, and `docs/security/security-model.md` document UID `10001`.
  3. `docker-compose.yml` lacks memory/CPU limits and mounts `chroma_data:/app/data` (while `README.md` documents `/app/data/chroma`), and `Dockerfile` does not configure `uvicorn --timeout-graceful-shutdown` or pre-warm the ONNX embedding cache.
  4. `LocalEmbeddingProvider` (`DefaultEmbeddingFunction`) downloads `all-MiniLM-L6-v2` at first runtime call into `/home/appuser/.cache/chroma/onnx_models/`. In an offline/air-gapped container without cached weights, the first RAG or memory call will fail.
- **Reproduction Steps:** Inspect `Dockerfile` line 20 (`useradd` has no `-u 10001`); run a fresh container offline with `RAG_EMBEDDING_PROVIDER=local` and call `POST /api/v1/knowledge/documents`.
- **Recommended Fix:** Pin UID/GID `10001` in `Dockerfile`, add Compose resource limits and explicit graceful shutdown timeout, document/pre-warm ONNX cache or offline fallback clearly, and execute full 10-point live Docker verification in Phase C.
- **Verification Method:** Live `docker compose build`, `docker compose up -d`, smoke verification, and container `down`/`up` volume persistence test.
- **Phase C Resolution:** Hardened `Dockerfile` (multi-stage build, `UID/GID 10001`, pre-warmed `all-MiniLM-L6-v2` ONNX cache, `STOPSIGNAL SIGTERM`, `--timeout-graceful-shutdown 30`), `.dockerignore`, `docker-compose.yml` (`init: true`, `stop_grace_period: 35s`, `mem_limit`/`cpus`, `no-new-privileges:true`, loopback DB/Redis ports), and added `docker-compose.prod.yml`. Validated via `docker compose config --quiet` (dev + prod) and `tests/test_docker_config.py`. Live `docker build` and container restart persistence remain deferred because the host Docker Desktop daemon (`//./pipe/dockerDesktopLinuxEngine`) is offline.

---

### Medium Severity

#### AUD-006: Multi-Agent Orchestration, HITL Resume, and Replay Omit `KnowledgeSearchTool` and MCP Tools by Default *(Resolved in Phase G)*
- **Severity:** Medium
- **Location:** `src/app/services/orchestration_service.py` (lines 55–79), `src/app/api/v1/endpoints/hitl.py` (lines 83–96), `src/app/replay/service.py` (lines 123–125), `src/app/agents/research_agent.py` (lines 50–92), `src/app/agents/data_agent.py` (lines 64–88)
- **Impact:**
  - `run_orchestrated_task()`, `hitl.resume_task()`, and `ReplayService.fork_and_replay()` pass only `SafeHTTPGetTool` and `CalculatorTool` when `tool_registry=None`, omitting `build_default_tool_registry(settings)` (`KnowledgeSearchTool` and approved MCP tools).
  - Additionally, `ResearchAgent.run()` never passes `tools=` to `self.provider.generate()` (only regex-scanning `task` for `http(s)://`), and `DataAgent.run()` passes only `self.calculator.to_openai_schema()` and ignores any non-calculator tool calls.
- **Reproduction Steps:** Ingest a document via `/api/v1/knowledge/documents`, enable MCP, and invoke `POST /api/v1/orchestration/run`; specialist agents routed through the API do not receive `knowledge_search` or `mcp.local.*` schemas.
- **Recommended Fix:** Wire `build_default_tool_registry(settings)` consistently across `run_orchestrated_task()`, `hitl.resume_task()`, and `ReplayService`, and allow `ResearchAgent`/`DataAgent` to expose/execute registered tools from `self.registry` (while respecting `CodeAgent`'s non-execution boundary).
- **Verification Method:** End-to-end integration test verifying `POST /api/v1/orchestration/run` can discover and execute both `knowledge_search` and `mcp.local.*` tools.
- **Phase G Resolution:** Wired `build_default_tool_registry(settings)` across `orchestration_service.py`, `hitl.py`, and `replay/service.py`; enabled general tool schema exposure and execution in `ResearchAgent` and `DataAgent`; added `ContextVar`-propagated `resource_filter` on `ToolExecutionContext` so `KnowledgeSearchTool` enforces caller tenant/ownership scoping inside orchestration; and updated `main.py` lifespan to respect `get_mcp_service` dependency overrides. Verified in `tests/test_phase_g_service_and_e2e.py`.

#### AUD-007: HITL Resume Lacks Pending-State Guard and Ignores `HITL_*` Settings *(Resolved in Phase E)*
- **Severity:** Medium
- **Location:** `src/app/hitl/service.py` (lines 87–128), `src/app/api/v1/endpoints/hitl.py` (lines 57–112), `src/app/services/orchestration_service.py` (line 77)
- **Impact:**
  1. `HITLService.resume_thread()` invokes `graph.ainvoke(Command(resume=...), config=config)` without checking `get_pending_approval(thread_id)`. Submitting a duplicate approval or resuming a non-existent/already-completed thread is not blocked with a clean `404`/`409` status.
  2. `run_orchestrated_task()` and `hitl.resume_task()` create `EscalationPolicy()` with hardcoded defaults instead of applying `settings.hitl_enabled`, `settings.hitl_confidence_threshold`, and `settings.hitl_max_specialist_retries`.
- **Reproduction Steps:** Call `POST /api/v1/hitl/resume/{thread_id}` twice for the same interrupted thread or for an unknown `thread_id`; also set `HITL_ENABLED=false` and submit `require_human_review=True` to `/api/v1/orchestration/run`.
- **Recommended Fix:** Validate pending interrupt state inside `resume_thread()` / `hitl.py` (returning `404` if thread not found, `409` if not awaiting approval) and build `EscalationPolicy` from `Settings` (respecting `hitl_enabled`).
- **Verification Method:** Add HITL security/edge-case tests for duplicate approval submissions, non-existent threads, and already-completed threads.
- **Phase E Resolution:** Added `HITLThreadNotFoundError` (`404`) and `HITLNoPendingApprovalError` (`409` for duplicate/non-pending resumes or mismatched `interrupt_id`) in `src/app/hitl/service.py` and `src/app/api/v1/endpoints/hitl.py`, and wired `HITL_ENABLED` / `HITL_CONFIDENCE_THRESHOLD` / `HITL_MAX_SPECIALIST_RETRIES` into `EscalationPolicy` across orchestration and HITL resume.

#### AUD-008: Single-Agent `/api/v1/agent/run` Bypasses Run-Scoped `ToolExecutionContext` & Lacks Generic Tool Timeouts *(Resolved in Phase E)*
- **Severity:** Medium
- **Location:** `src/app/services/agent_service.py` (line 70), `src/app/agents/tool_calling_agent.py` (line 40), `src/app/tools/registry.py` (line 188)
- **Impact:**
  1. `run_agent_task()` calls `await agent.run(task)` without creating a `ToolExecutionContext` from `settings.max_tool_calls_per_run` and `settings.tool_failure_disable_threshold`. Inside `ToolRegistry.execute()`, `context=None` creates a fresh per-call `ToolExecutionContext()`, bypassing run-scoped budgets and 3-failure disablement on `/api/v1/agent/run`.
  2. `ToolRegistry.execute()` awaits `tool.execute(**arguments)` without a generic timeout (`asyncio.wait_for`), so hung MCP or custom tools can block indefinitely.
- **Reproduction Steps:** Run `/api/v1/agent/run` with an agent that makes >10 tool calls or fails a tool 3+ consecutive times; calls are not blocked.
- **Recommended Fix:** Construct `ToolExecutionContext` from `settings` in `run_agent_task()` and pass it to `agent.run(task, context=...)`; wrap `tool.execute(**arguments)` in `asyncio.wait_for` with a configurable tool timeout (`error_category="timeout"`).
- **Verification Method:** Unit tests for single-agent budget/failure enforcement and tool timeout handling in `ToolRegistry.execute()`.
- **Phase E Resolution:** Wired `ToolExecutionContext` into `run_agent_task()` (`src/app/services/agent_service.py`), wired `ToolGuardrails` limits from `Settings`, and added `tool_execution_timeout` (`30.0s` default) with `asyncio.wait_for` in `ToolRegistry.execute()`. Verified in `tests/test_security_hardening.py`.

#### AUD-009: `SafeHTTPGetTool` Uses Blocking `socket.getaddrinfo` with TOCTOU DNS-Rebinding Window *(Resolved in Phase E)*
- **Severity:** Medium
- **Location:** `src/app/tools/http_tool.py` (lines 71–149)
- **Impact:** `_validate_and_resolve_url()` calls synchronous `socket.getaddrinfo()` on the event loop thread and does not pin the validated IP for `httpx.AsyncClient`, leaving both an event-loop stall risk and a TOCTOU DNS-rebinding gap. Embedded URL userinfo (`https://user:pass@httpbin.org`) is also not explicitly rejected.
- **Reproduction Steps:** Inspect `http_tool.py` lines 107 and 149; DNS resolution occurs via `socket.getaddrinfo`, then `httpx.AsyncClient` resolves the hostname independently.
- **Recommended Fix:** Offload `socket.getaddrinfo()` via `asyncio.to_thread()` / `loop.getaddrinfo()`, reject URLs containing `username`/`password`, and validate/pin resolved IPs or transport connection addresses where practical.
- **Verification Method:** Async tests for embedded URL credentials, timeout handling, and DNS-rebinding/SSRF payloads.
- **Phase E Resolution:** Offloaded DNS lookup via `asyncio.to_thread(socket.getaddrinfo, ...)`, added embedded-credential, control-char, and IPv4-mapped IPv6 SSRF checks, and pinned connections to the validated IP with explicit `Host` + `sni_hostname`. Verified in `tests/test_security_hardening.py` and `tests/test_http_tool.py`.

#### AUD-010: Readiness Endpoint Does Not Reflect ChromaDB Health or Documented Subsystem Details *(Resolved in Phase D)*
- **Severity:** Medium
- **Location:** `src/app/services/health.py`, `src/app/models/schemas/health.py`, `docs/operations/health-and-readiness.md`, `docs/api/overview.md`
- **Impact:** `get_readiness_status()` checks only PostgreSQL (`check_postgres_readiness()`). If Chroma persistence directories are unwritable or corrupted (or MCP fails when `MCP_ENABLED=true`), `GET /api/v1/health` still returns `200 OK` `"healthy"`. Furthermore, the response omits the subsystem breakdown documented in `health-and-readiness.md` and `docs/api/overview.md`.
- **Reproduction Steps:** Point `RAG_PERSIST_DIRECTORY` to an unwritable path or corrupt store with `CHECKPOINT_BACKEND=memory` and call `GET /api/v1/health`; returns `200 OK`.
- **Recommended Fix:** Add lightweight non-destructive ChromaDB directory/collection readiness check (when `rag_enabled` or `memory_enabled`) without breaking existing `HealthResponse` required fields, and reconcile `health-and-readiness.md` / `docs/api/overview.md` with the exact contract.
- **Verification Method:** Readiness tests simulating unreachable PostgreSQL and unwritable Chroma storage.
- **Phase D Resolution:** Added `check_chroma_readiness()` and `dependencies` map on `HealthResponse` (`checkpointer`, `vector_store`, `memory_store`, `redis: "non_critical"`), returning `503 Service Unavailable` when PostgreSQL or ChromaDB persistence is unhealthy; updated `docs/operations/health-and-readiness.md`.

#### AUD-011: Raw Exception Strings Exposed in HTTP Error Responses *(Resolved in Phase E)*
- **Severity:** Medium
- **Location:** `src/app/api/v1/endpoints/agent.py` (line 45), `orchestration.py` (line 57), `hitl.py` (line 172), `knowledge.py` (lines 54, 87, 183, 211), `memory.py` (line 52), `src/app/services/orchestration_service.py` (line 260)
- **Impact:** Unexpected internal exceptions return `str(exc)` directly in HTTP responses (and in `OrchestrationRunResponse.answer`/`metadata["error"]`), potentially leaking internal connection strings, file paths, or stack details.
- **Reproduction Steps:** Trigger an unhandled internal exception inside an endpoint (e.g., broken DB connection string or store error); `detail` echoes `str(exc)`.
- **Recommended Fix:** Log full details server-side and return sanitized generic/categorized error messages in HTTP 500 responses (while keeping safe validation messages for 4xx/503 where tests expect them).
- **Verification Method:** API error-handling tests verifying internal exception details/credentials are not leaked in HTTP 500 responses.
- **Phase E Resolution:** Sanitized HTTP `500` responses across `agent.py`, `orchestration.py`, `hitl.py`, `knowledge.py`, `memory.py`, and `orchestration_service.py` error answers/metadata while preserving server-side `logger.exception` diagnostics. Verified in `tests/test_security_hardening.py`.

#### AUD-012: Widespread Documentation Drift Across API, Config, Benchmarks, Security, and Architecture Docs
- **Severity:** Medium
- **Location:** `docs/api/overview.md`, `docs/development/configuration.md`, `docs/development/setup.md`, `docs/development/benchmarks.md`, `docs/development/testing.md`, `docs/security/security-model.md`, `docs/architecture/overview.md`, `docs/architecture/component-map.md`, `docs/architecture/runtime-flow.md`, `README.md`
- **Impact:** Operators and reviewers following the docs will encounter non-existent environment variables, wrong API payloads, and broken source links:
  - `configuration.md`, `setup.md`, and `README.md` instruct setting `DATABASE_URL=""` (does not switch to `MemorySaver`; requires `CHECKPOINT_BACKEND=memory`), `MOCK_LLM_RESPONSE`, and `CHROMA_PERSIST_DIR` (neither exists in `Settings`), plus mismatched names/defaults (`RAG_EMBEDDING_PROVIDER=onnx` vs `local`, `RAG_CHUNK_SIZE=500` vs `800`, `TOOL_MAX_*` vs `MAX_TOOL_CALLS_PER_RUN`/`TOOL_FAILURE_DISABLE_THRESHOLD`/`TOOL_MAX_INPUT_SIZE_BYTES`, `OTEL_EXPORTER_OTLP_ENDPOINT` which does not exist).
  - `docs/api/overview.md` documents outdated request/response shapes for `/health`, `/api/v1/health`, `/api/v1/agent/run`, `/api/v1/orchestration/replay`, `/api/v1/hitl/pending/{thread_id}`, `/api/v1/hitl/resume/{thread_id}`, and `/api/v1/memory`.
  - `docs/development/benchmarks.md` references non-existent files `src/app/evaluation/dataset.py` (actual: `fixtures.py`) and `src/app/llm/cost.py` (actual: `src/app/observability/cost.py`), and non-existent exception classes `ToolBudgetExceededError` / `ToolExecutionError`.
  - `docs/security/security-model.md` claims `y <= 10000` (actual: `1000`), output truncation (actual: rejection), Pydantic secret fields (actual: `str`), replay schema validation (actual: JSON size/serialization only), and UID `10001` (actual: default `useradd` UID).
  - `README.md` & `docs/architecture/*` cite `MAX_ITERATIONS = 10` (actual: `MAX_ORCHESTRATION_STEPS = 8`) and memory consolidation `> 0.85` (actual default: `0.90`); `docs/development/testing.md` omits `test_canonical_demo.py`.
- **Reproduction Steps:** Compare `src/app/core/config.py`, `src/app/models/schemas/*.py`, and `src/app/replay/models.py` directly against `docs/development/configuration.md` and `docs/api/overview.md`.
- **Recommended Fix:** Update all documentation systematically in Phase J (and security/benchmark docs in Phases E/H) to match verified implementation and schemas.
- **Verification Method:** Cross-reference every documented endpoint, env var, file link, and metric against source code and `/openapi.json`.

---

### Low Severity

#### AUD-013: Accidental Uncommitted Working-Tree Edits and Ruff Format Failure *(Resolved in Phase B)*
- **Severity:** Low
- **Location:** `.env.example` (line 137: stray `*`), `src/app/observability/spans.py` (line 1: stray blank line)
- **Impact:** `ruff format --check .` fails in CI/local checks due to `spans.py`, and `.env.example` ends with an invalid `*` line.
- **Reproduction Steps:** Run `git diff` and `ruff format --check .`.
- **Recommended Fix:** Inspect diffs and revert both accidental 1-line edits in Phase B.
- **Verification Method:** `git status` clean and `ruff format --check .` exits `0`.
- **Phase B Resolution:** Inspected exact diffs (`+*` in `.env.example` and leading blank line in `src/app/observability/spans.py`), reverted both accidental edits, and verified `ruff check .` (`All checks passed!`), `ruff format --check .` (`193 files already formatted`), and `pytest tests/ -q` (`328 passed in 52.48s`).

#### AUD-014: Duplicate AST Evaluator in Local MCP Server Missing Base/Length Guards *(Resolved in Phase E)*
- **Severity:** Low
- **Location:** `src/app/mcp/servers/local_tools.py` (lines 14–80) vs `src/app/tools/calculator.py` (lines 33–104)
- **Impact:** `local_tools.py` duplicates `CalculatorTool`'s AST logic without the `300`-char expression length cap or base/exponent overflow guard (`left > 10000 and right > 100`), allowing e.g. `999999999 ** 1000` to consume excessive CPU/memory.
- **Reproduction Steps:** Call `evaluate_safe_expression("999999999 ** 1000")` in `local_tools.py`.
- **Recommended Fix:** Extract or share a single bounded AST evaluator helper across `CalculatorTool` and `local_tools.py`.
- **Verification Method:** Unit tests on `local_tools` verifying long expressions and large base/exponent combinations are rejected.
- **Phase E Resolution:** Unified `local_tools.evaluate_safe_expression` onto `CalculatorTool._eval_node` with `300`-char cap, bool-constant rejection, and base/exponent limits. Verified in `tests/test_security_hardening.py`.

#### AUD-015: `TelemetryManager.shutdown()` Does Not Reset `_tracer_provider` & `FastAPIInstrumentor` Ordering *(Resolved in Phase F)*
- **Severity:** Low
- **Location:** `src/app/observability/telemetry.py` (lines 153–165), `src/app/main.py` (lines 78–82)
- **Impact:** `TelemetryManager.shutdown()` shuts down `_meter_provider` but leaves `_tracer_provider` set without calling `shutdown()`, preventing clean re-initialization across multiple `create_app()`/`TestClient` lifespans. Also, `FastAPIInstrumentor.instrument_app()` runs inside `create_app()` before `lifespan()` initializes `TelemetryManager`.
- **Reproduction Steps:** Inspect `telemetry.py` `shutdown()` lines 153–165 and `main.py` lines 78–82.
- **Recommended Fix:** Shut down and reset `_tracer_provider` cleanly in `shutdown()` (while keeping test isolation safe), and verify HTTP request spans link properly with `orchestration.run` child spans.
- **Verification Method:** Lifespan integration test verifying HTTP + orchestration parent/child spans in `BoundedInMemorySpanExporter`.
- **Phase F Resolution:** Added `_DelegatingSpanProcessor` + `_SafeSpanExporter` in `src/app/observability/telemetry.py`, duplicate-initialization guard (`_config_key`), graceful `force_flush()` + delegate `shutdown()` on teardown, and HTTP correlation middleware (`X-Execution-ID`, `X-Trace-ID`) in `src/app/main.py`. Verified across repeated startup/shutdown cycles in `tests/test_observability_readiness_phase_f.py`.

#### AUD-016: Memory Stats 1000-Record Cap, Expired-Memory Filtering After `top_k`, & BM25 Full-Chunk Embedding Fetch
- **Severity:** Low
- **Location:** `src/app/memory/service.py` (line 156), `src/app/memory/stores/chroma_memory_store.py` (lines 197–226), `src/app/rag/chroma_store.py` (line 182)
- **Impact:** `MemoryService.get_stats()` truncates stats at `limit=1000`; `ChromaMemoryStore.search_memories()` filters `record.is_expired` after querying `n_results = min(top_k, count)`, which can return fewer than `top_k` live results; `ChromaVectorStore.get_all_chunks()` loads all vector embeddings during BM25 scoring.
- **Reproduction Steps:** Store `top_k` expired records and `top_k` active records with lower similarity, then search with `top_k`; expired records consume result slots.
- **Recommended Fix:** Fetch an expanded candidate pool (or filter `expires_at` / cleanup) before slicing `top_k`, and avoid fetching embeddings during BM25-only chunk scans where not needed.
- **Verification Method:** Unit test confirming expired memories do not crowd out active memories in `search_memories()`.

#### AUD-017: `ToolGuardrails` Ignores Unknown Arguments & CORS Missing Production Wildcard Check *(Partially Resolved in Phase E)*
- **Severity:** Low
- **Location:** `src/app/tools/guardrails.py` (line 184), `src/app/main.py` (lines 85–91)
- **Impact:** `ToolGuardrails._validate_schema()` skips unknown argument keys (`if param_name not in properties: continue`) unless explicitly checked; `CORSMiddleware` sets `allow_credentials=True` without rejecting `CORS_ORIGINS=["*"]` in `APP_ENV=production`.
- **Reproduction Steps:** Pass extra unexpected kwargs to a tool with a defined `parameters_schema`; validation passes. Configure `APP_ENV=production` with `CORS_ORIGINS="*"`; `Settings` accepts it.
- **Recommended Fix:** Enforce `additionalProperties` (defaulting strict when `properties` is declared and `additionalProperties` is `False` or absent, checking existing tool/test compatibility) and disallow `CORS_ORIGINS="*"` when `APP_ENV=production`.
- **Verification Method:** Unit tests in `test_tool_guardrails.py` and `test_production_config.py`.
- **Phase E Resolution:** `ToolGuardrails._validate_schema()` now rejects undeclared parameters unless `additionalProperties: true` is specified, and `_validate_url_structure()` rejects embedded credentials. Production `CORS_ORIGINS="*"` guard remains open (deferred to Phase F/J or production deployment hardening).

---

## 6. Phase E — Security Audit & Hardening Log

- **Modified / Added Files:** `src/app/core/config.py`, `src/app/api/v1/endpoints/{agent,orchestration,hitl,knowledge,memory}.py`, `src/app/rag/ingestion.py`, `src/app/tools/{calculator,guardrails,http_tool,registry}.py`, `src/app/mcp/servers/local_tools.py`, `src/app/services/{agent_service,orchestration_service}.py`, `src/app/hitl/{models,policies,service}.py`, `src/app/models/schemas/hitl.py`, `tests/test_security_hardening.py` (new), `docs/security/security-review.md` (new), `docs/security/security-model.md`.
- **Remaining Unresolved Items at End of Phase E:** Phase F–J items (`AUD-012`, `AUD-016`). (`AUD-017` resolved in Phase E.1; `AUD-015` resolved in Phase F; `AUD-006` resolved in Phase G.)

---

## 7. Phase E.1 — Authentication, RBAC & Resource Ownership Log

- **Added / Modified Backend Files:** `src/app/auth/{__init__,models,providers,dependencies,ownership}.py` (new), `src/app/core/config.py`, `src/app/main.py`, `src/app/api/v1/endpoints/{agent,orchestration,hitl,knowledge,memory,mcp,llm}.py`, `src/app/tools/{base,execution_context,http_tool,registry}.py`, `src/app/services/{agent_service,orchestration_service}.py`, `src/app/replay/service.py`, `src/app/orchestration/graph.py`, `src/app/memory/{models,service}.py`, `src/app/memory/stores/chroma_memory_store.py`, `src/app/rag/chroma_store.py`, `requirements.txt`, `pyproject.toml`, `.env.example`.
- **Key Security Controls Implemented:**
  - Fail-closed OIDC & JWT validation via `PyJWT[crypto]` (`HS256`–`EdDSA`, rejecting `alg=none`, validating signature/`iss`/`aud`/`exp`/`nbf`/`sub`) with both `Authorization: Bearer` and HTTPOnly BFF cookie extraction.
  - Deny-by-default RBAC (`Admin` vs `Operator` roles mapped onto 18 `Permission` values) across all `/api/v1/*` operational endpoints, keeping `/health` and `/api/v1/health` public for container probes.
  - Backend resource ownership and tenant isolation via PostgreSQL `resource_ownership` + Chroma metadata (`owner_id`, `tenant_id`) enforced on threads, replay, HITL pending/resume, knowledge docs, and semantic memories.
  - `ToolRegistry.execute()` permission checks (`mcp:execute`, `tool:sensitive`) wired through `ToolExecutionContext`.
  - Strict production config and startup validation (`AUTH_MODE=dev`, `AUTH_DEV_BYPASS_ENABLED=true`, wildcard `CORS_ORIGINS=*`, `<32`-char `JWT_SECRET_KEY`, and missing JWT/OIDC keys rejected in `APP_ENV=production`).
- **Verification & Remaining Residual Risks:**
  - Added `tests/test_auth_and_ownership.py`; existing API test fixtures and `scripts/run_demo.py` opt into explicit `auth_mode="dev", auth_dev_bypass_enabled=True` without setting global dev env vars.
  - Residual risks: stateless JWT revocation before expiry depends on short token TTLs/OIDC issuer controls; ingress WAF/rate-limiting remains an infrastructure deployment control.

---

## 8. Phase F — Observability & Operational Readiness Log

- **Modified / Added Files:** `src/app/observability/{__init__,telemetry,spans,metrics,redaction}.py`, `src/app/core/logging.py`, `src/app/main.py`, `src/app/services/{health,mcp_service,orchestration_service}.py`, `src/app/agents/tool_calling_agent.py`, `src/app/tools/registry.py`, `src/app/rag/service.py`, `src/app/hitl/service.py`, `src/app/orchestration/graph.py`, `tests/test_observability_readiness_phase_f.py` (new), `docs/operations/{health-and-readiness,deployment,final-audit-report}.md`.
- **Key Improvements Implemented:**
  - Telemetry lifecycle hardening: `_SafeSpanExporter`, `_DelegatingSpanProcessor`, duplicate-init prevention (`_config_key`), graceful flush/shutdown, and repeated multi-cycle re-initialization.
  - End-to-end trace & correlation propagation: HTTP middleware binds `X-Execution-ID` / `X-Trace-ID` and ContextVar `execution_id`; added `agent.task` and `rag.query` spans; handled `asyncio.CancelledError` and LangGraph `NodeCancelledError` accurately on spans and metrics.
  - Metrics & log hygiene: added `"authorization_error"` / `"cancelled"` tool failure categories, expanded `ALLOWED_RAG_STRATEGIES` (`rrf`, `weighted`, `semantic`, `bm25`), added structured logging filter/formatter with `trace_id` + `execution_id` and regex scrubbing of Bearer/JWTs, API keys, headers, and DSN credentials, and normalized HITL `reason_category`.
  - Readiness checks: `/api/v1/health` now evaluates `llm_provider` and `mcp` alongside PostgreSQL `checkpointer`, Chroma `vector_store` / `memory_store`, and `redis` (`non_critical`).
- **Residual Risks / Unverified External Integrations:**
  - In-process telemetry uses `memory`/`console`/`none` exporters; an external OTLP collector / APM backend is not configured or tested here.
  - Live PostgreSQL, live Docker container probes, and live external LLM/OIDC endpoints remain offline/mocked pending Docker Desktop and deployment environment setup.

---

## 9. Phase G — End-to-End Integration Testing Log

- **Modified / Added Files:** `pyproject.toml` (`unit`, `api`, `service_backed`, `e2e` markers), `src/app/tools/{execution_context,registry,knowledge_search}.py`, `src/app/services/{agent_service,orchestration_service}.py`, `src/app/api/v1/endpoints/{agent,hitl}.py`, `src/app/agents/{research_agent,data_agent}.py`, `src/app/replay/service.py`, `src/app/main.py`, `tests/integration_fixtures.py` (new), `tests/test_phase_g_service_and_e2e.py` (new), `docs/development/testing.md`, `docs/operations/{deployment,final-audit-report}.md`.
- **Workflows Verified (`tests/test_phase_g_service_and_e2e.py`):**
  - **Auth & Ownership API (`api`)**: `401` on protected endpoints, secret-free error responses, `/health` & `/api/v1/health` exemptions, Admin vs Operator RBAC, cross-user memory/document isolation.
  - **Full Orchestration Flows (`e2e`)**: Research -> Final, Data + Calculator -> Final, Code + Calculator + real local MCP (`mcp.local.text_stats`) -> Final, budget ceilings (`budget_exceeded`), node cancellation (`cancelled`), and `X-Execution-ID`/OpenTelemetry propagation.
  - **Service-Backed RAG & Persistence (`service_backed`)**: Real disk-persisted ChromaDB (`PersistentClient`) upload, semantic/hybrid search, `knowledge_search` inside orchestrated `ResearchAgent` runs with caller ownership scoping, document deletion survival across store re-open, memory persistence across app restarts, and PostgreSQL failure -> readiness recovery harness.
  - **HITL & MCP Security (`e2e`, `service_backed`)**: HITL pending/inspect/approve/reject/403/409 flows, real MCP discovery, Operator MCP block (`authorization_error`), tool timeout, and oversized/non-JSON untrusted output rejection.
- **Unverified / Unavailable External Dependencies:** Live PostgreSQL 16 (`127.0.0.1:5432` unreachable) and Docker Desktop (`//./pipe/docker_engine` unavailable) could not be exercised live on this host; LLM completions remain deterministically mocked via `MockLLMProvider`.

---

## 10. Phase H — Performance Benchmarking & Capacity Analysis Log

- **Modified / Added Files:** `benchmarks/{__init__.py,README.md,config/*,reporting/*,scenarios/*,runners/*}`, `benchmarks/results/phase_h_baseline.json`, `pyproject.toml` (`benchmark`, `performance`, `load` markers), `tests/test_phase_h_benchmarks.py`, `docs/operations/{performance-benchmarking.md,final-audit-report.md}`, `README.md`.
- **Key Capabilities Implemented:**
  - Offline-first reproducible configuration (`benchmarks/config/benchmark_config.yaml`) enforcing explicit opt-in (`--allow-real-provider`) before invoking paid external LLMs, plus configurable baseline regression thresholds (`p50 > 15%`, `p95 > 20%`, `throughput drop > 15%`, `error_rate +0.02`, sub-millisecond noise guard).
  - High-resolution `perf_counter()` latency stats with small-sample (`N < 100`) caveats, zero-dependency Win32/POSIX RSS & CPU% sampler, pure-Python SVG chart generation, JSON/CSV exporters, and Markdown reports.
  - Six end-to-end benchmark scenarios covering individual agents, all 5 LangGraph workflows (with per-node stream breakdown & overhead vs single agent), native/RAG/HTTP-local-server/SSRF/MCP tools, ChromaDB RAG scaling (`100`/`500`/`1000` docs + cached local ONNX probe), authenticated FastAPI ASGI load testing, and timeout/guardrail/fault/cancellation recovery.
- **Measured Baseline (`run-20261126T102033Z-de6615`, `MockLLMProvider`, 0.0% errors):**
  - Single-agent `tool_calling_agent` p50 = `0.54 ms`; multi-agent orchestration p50 = `40.14 ms` (`workflow_1`) to `89.36 ms` (`workflow_5`).
  - RAG vector-only (`semantic`) stayed flat (`12.2–17.3 ms` across `100–1000` docs), while `hybrid_rrf` scaled linearly (`31.9 → 183.2 ms` due to per-query BM25 rebuilds); sequential per-doc ingest ranged `57.3–87.6 ms/doc`; cached local ONNX `embed_query` averaged `2.22 s` p50.
  - Concurrent in-process ASGI (`POST /api/v1/orchestration/run` with JWT + persistent Chroma memory) reached `8.7 req/s` peak (`c=25`, p50 = `2.81 s`, RSS ~`281 MB`), highlighting synchronous Chroma/SQLite serialization as the primary single-worker throughput bottleneck.
- **Unverified / Unavailable Infrastructure:** Live PostgreSQL checkpointer latency and Docker container benchmarks remain unexecuted while Postgres and Docker Desktop are offline on the host.

#### AUD-018: CI Lacks Docker Build Verification & Local Residual Artifacts Exist *(Partially Resolved in Phase B)*
- **Severity:** Low
- **Location:** `.github/workflows/ci.yml`, `data/`, `scratch/`
- **Impact:** `.github/workflows/ci.yml` verifies `ruff` and `pytest` but does not run `docker build` / `docker compose config` checks. Local `data/chroma/` and `data/chroma_memory/` SQLite files exist from prior local runs (ignored by `.gitignore`), and `scratch/` contains two ad-hoc verification scripts (`verify_milestone2.py`, `verify_phase6.py`).
- **Reproduction Steps:** Inspect `.github/workflows/ci.yml` and directory contents.
- **Recommended Fix:** Add non-billable Docker build / Compose config validation to `.github/workflows/ci.yml` in Phase B/C and ensure `.dockerignore` excludes `data/` as well as `scratch/`.
- **Verification Method:** Inspect updated `.github/workflows/ci.yml` and `.dockerignore`.
- **Phase B Resolution:** Updated `.github/workflows/ci.yml` with a `docker-build` job running `docker compose config --quiet` and `docker build -t multi-agent-orchestration-platform:ci .`, plus `timeout-minutes: 15` on CI jobs (`.dockerignore` hardening deferred to Phase C).

---

## 4. Phase B — Cleanup & CI Verification Log

- **Branch:** `feature/final-verification-deployment-readiness`
- **Modified Files:** `.env.example` (removed trailing `*`), `src/app/observability/spans.py` (removed leading blank line), `.github/workflows/ci.yml` (added `docker-build` job + job timeouts).
- **Verification Results:**
  - `git diff -- .env.example src/app/observability/spans.py`: Empty (both accidental edits cleanly reverted).
  - `ruff check .`: Passed (`All checks passed!`).
  - `ruff format --check .`: Passed (`193 files already formatted`).
  - `pytest tests/ -q`: Passed (**328 passed in 52.48s**, 0 failed, 0 skipped, 0 unexpected skips/xfails, 0 paid API calls).
- **CI Review:** Workflow uses minimal `contents: read` permissions, Python 3.12 with pip dependency caching over `requirements.txt` and `requirements-dev.txt`, no exposed secrets, and now verifies Docker Compose config and `docker build`.

---

## 5. Phase C & D — Docker Hardening & Persistence Verification Log

- **Phase C Modified Files:** `Dockerfile`, `.dockerignore`, `docker-compose.yml`, `docker-compose.prod.yml` (new), `.github/workflows/ci.yml`, `tests/test_docker_config.py` (new), `docs/operations/deployment.md`.
- **Phase D Modified Files:** `src/app/core/config.py`, `src/app/memory/working_memory.py`, `src/app/models/schemas/health.py`, `src/app/services/health.py`, `tests/test_persistence_reliability.py` (new), `docs/operations/health-and-readiness.md`.
- **Compose Config Validation:** `docker compose config --quiet` (dev) and `docker compose -f docker-compose.yml -f docker-compose.prod.yml config --quiet` (prod) both exited `0`.
- **Unresolved / Environment-Blocked Risks:** Live `docker build`, live container startup, PostgreSQL container checkpoint persistence, and Docker named-volume restart survival could not be executed locally because Docker Desktop (`//./pipe/dockerDesktopLinuxEngine`) was offline on the host. Persistence across restart was verified locally on disk for ChromaDB (`RAGService` + `ChromaMemoryStore`) and via async pool/concurrency/outage mocks for PostgreSQL.

---

## 3. Recommended Execution Order

Following the incremental verification plan:
1. **Phase B (Cleanup & CI):** Inspect/revert accidental diffs in `.env.example` and `src/app/observability/spans.py`, re-verify `ruff check .`, `ruff format --check .`, and `pytest tests/ -q`.
2. **Phase C & D (Docker & Persistence):** Harden `Dockerfile` (UID `10001`, graceful shutdown, `.dockerignore`), `docker-compose.yml` (resource limits, env/DSN safety), `working_memory.py` (lock inside `init_checkpointer`, safe URL credential handling), and `health.py` (Chroma + Postgres readiness), then run live Docker & persistence verification if Docker daemon is available.
3. **Phase E (Security):** Fix bounded streaming upload in `knowledge.py`, sanitize HTTP 500 error responses, wire `ToolExecutionContext` + tool timeouts + HITL pending-state guard + `Settings` policy wiring, add security tests, and write `docs/security/security-review.md`.
4. **Phase F, G, H (Observability, E2E, Benchmarks):** Audit/fix OTel lifecycle & optional collector config, wire RAG/MCP tools into orchestration/replay/HITL, run full E2E and failure-mode tests, and verify offline benchmarks.
5. **Phase I & J (AWS Readiness & Docs):** Design AWS architecture + cost analysis before any Terraform work, and reconcile all documentation (`README.md`, `docs/api/overview.md`, `docs/development/configuration.md`, etc.).
