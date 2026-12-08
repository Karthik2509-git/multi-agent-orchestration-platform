# Operational Troubleshooting & Diagnostics

This guide provides remediation steps for common operational issues encountered during local development and deployment.

---

## 1. Readiness Check Returns 503 (`database: disconnected`)

### Symptoms
- `GET /health` returns `200 OK`, but `GET /api/v1/health` returns `503 Service Unavailable`.
- Log shows `Failed to initialize PostgreSQL checkpointer pool`.

### Root Cause
- PostgreSQL container has not finished initializing its authentication or database schema.
- Or `DATABASE_URL` credentials / host configuration are incorrect.

### Diagnostic & Remediation
1. Verify PostgreSQL container status:
   ```bash
   docker compose ps postgres
   ```
2. Inspect PostgreSQL startup logs:
   ```bash
   docker compose logs postgres
   ```
3. Test connectivity directly using `pg_isready`:
   ```bash
   docker compose exec postgres pg_isready -U postgres -d multi_agent_db
   docker compose exec postgres pg_isready -U postgres -d orchestrator_db
   ```
4. **Self-Healing Verification**: Wait 5–10 seconds and re-query `GET /api/v1/health`. The platform will automatically re-attempt pool initialization without requiring an application restart.

---

## 2. Chroma Vector Store Permission Denied in Container

### Symptoms
- Container startup log shows `PermissionError: [Errno 13] Permission denied: '/app/data/chroma'`.

### Root Cause
- Volume directory mounted to `/app/data/chroma` was created on the host by a root process, while the container runs as unprivileged `appuser` (UID 10001).

### Diagnostic & Remediation
1. The `Dockerfile` includes `RUN mkdir -p /app/data && chown -R appuser:appuser /app/data`.
2. When mounting named volumes with Docker Compose, Docker initializes permissions to match the image mount point.
3. If using host bind mounts on Linux hosts, adjust permissions:
   ```bash
   sudo chown -R 10001:10001 ./data/chroma
   ```

---

## 3. Tool Execution Budget Exhausted

### Symptoms
- Orchestration response contains incomplete answers with warning:
  `Tool execution budget exhausted (10 calls). Please synthesize answer with existing data.`

### Root Cause
- The multi-agent workflow encountered a task requiring more tool interactions than permitted by `TOOL_MAX_CALLS_PER_RUN` (default 10).
- The multi-agent workflow encountered a task requiring more tool interactions than permitted by `MAX_TOOL_CALLS_PER_RUN` (default 10).

### Diagnostic & Remediation
1. Inspect the agent execution trajectory to verify whether agents were trapped in an inefficient querying loop.
2. If the task legitimately requires additional tool calls, adjust the ceiling in `.env`:
   ```ini
   TOOL_MAX_CALLS_PER_RUN=20
   MAX_TOOL_CALLS_PER_RUN=20
   ```

---

## 4. HTTP Tool Rejection (`Domain or IP forbidden`)

### Symptoms
- `http_get` returns `ToolResult(success=False, error="URL domain 'example.com' is not in allowed domains")` or `Resolved IP is in a restricted private/loopback range`.

### Root Cause
- Platform SSRF protections enforce:
  1. A strict domain allowlist (`ALLOWED_HTTP_DOMAINS`).
  2. Blocking of private IPs (`10.0.0.0/8`, `172.16.0.0/12`, `192.168.0.0/16`), loopback (`127.0.0.0/8`), and cloud metadata (`169.254.169.254`).

### Diagnostic & Remediation
1. Verify target domain:
   Only explicitly permitted public domains are reachable. To add a legitimate external API, update `.env`:
   ```ini
   ALLOWED_HTTP_DOMAINS=["httpbin.org", "api.github.com", "api.weather.gov"]
   ```
2. **Never** attempt to whitelist internal hostnames (`localhost`, `10.0.0.1`, `postgres`) as this violates platform security invariants.

---

## 5. Thread Paused at `interrupted` Status

### Symptoms
- `POST /api/v1/orchestration/run` returns `status: "interrupted"`.

### Root Cause
- An agent proposed an action flagged as sensitive or supervisor routing confidence fell below $0.65$, triggering a Human-in-the-Loop approval gate.

### Diagnostic & Remediation
1. Inspect pending action details:
   ```bash
   curl http://127.0.0.1:8000/api/v1/hitl/pending/{thread_id}
   ```
2. Approve or reject to resume execution:
   ```bash
   curl -X POST http://127.0.0.1:8000/api/v1/hitl/resume/{thread_id} \
     -H "Content-Type: application/json" \
     -d '{"decision": "approve", "feedback": "Approved by administrator"}'
   ```

---

## 6. LLM Provider & RAG Embedding Errors

### Symptoms & Causes

1. **HTTP `503 Service Unavailable` (`<PROVIDER>_API_KEY is not configured`):**
   - `LLM_PROVIDER` defaults to `openrouter`, and there is **no** automatic fallback to `mock`.
   - Or you edited `.env` / set shell variables without restarting Uvicorn (`get_settings()` uses `@lru_cache`), or ran via `docker-compose.yml` (which does not forward `LLM_*` or `RAG_EMBEDDING_PROVIDER` without `env_file:` / `environment:` overrides).
   - For Gemini, `GeminiLLMProvider` and `/api/v1/llm/providers` require **`GEMINI_API_KEY`** (setting only `GOOGLE_API_KEY` is ignored by the factory).
2. **Invalid API key (`AuthenticationError` / `APIError`):**
   - `/api/v1/agent/run` returns `status: "error"` with `<Provider> service error: ...`; `/api/v1/orchestration/run` and `/api/v1/knowledge/query` log the error and fail the request (`500` or agent error node).
   - Verify `GET /api/v1/llm/providers` reports `configured: true`, rotate/re-enter the key without extra quotes or whitespace, and restart Uvicorn.
3. **Unsupported provider or model (`ValueError` or `NotFoundError` / `BadRequestError`):**
   - Only `openrouter`, `gemini`, `groq`, `mock`, and `openai` are accepted by `LLM_PROVIDER` (any other value fails startup/settings validation; Anthropic models require `LLM_PROVIDER=openrouter`).
   - If the provider rejects `*_MODEL` (e.g., deprecated or inaccessible model ID), reset to the documented default (`openrouter/free`, `gemini-2.5-flash`, `llama-3.3-70b-versatile`, `gpt-4o-mini`) and restart.
4. **Rate limits (`RateLimitError` / HTTP `429` from upstream):**
   - A single `/api/v1/orchestration/run` call invokes multiple LLM turns (`supervisor`, specialists, and `final`, up to `MAX_ORCHESTRATION_STEPS = 8`), consuming free-tier RPM/TPM faster than single-turn prompts. Retry after cooldown, switch to a single-agent `/api/v1/agent/run` test, or switch to another free-tier provider.
5. **Connection or timeout errors (`APIConnectionError`, `APITimeoutError`):**
   - Check outbound HTTPS access to `openrouter.ai`, `generativelanguage.googleapis.com`, `api.groq.com`, or `api.openai.com` and proxy/DNS settings. Note `Settings` does not expose a custom LLM timeout variable.
6. **Chroma embedding dimension mismatch (`RAG` or `Memory` errors):**
   - Switching `RAG_EMBEDDING_PROVIDER` between `mock` (`64d`), `local` (`384d`), and `openai` (`1536d`) against an already-populated `RAG_PERSIST_DIRECTORY` or `MEMORY_PERSIST_DIRECTORY` fails vector search/upsert. Point those directories to clean paths or re-ingest documents/memories after switching.
