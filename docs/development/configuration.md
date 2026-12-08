# Configuration Reference

All settings are defined via Pydantic `BaseSettings` in [src/app/core/config.py](../../src/app/core/config.py) and loaded from `.env` or environment variables (case-insensitive).

---

## 1. Application & CORS Settings

| Variable | Type | Default | Description |
|---|---|---|---|
| `APP_NAME` | string | `"Multi-Agent Orchestration Platform"` | OpenAPI title |
| `APP_ENV` | string | `"development"` | `development \| staging \| production` |
| `APP_VERSION` | string | `"0.1.0"` | Service version string |
| `DEBUG` | boolean | `false` | Enables `/docs` & `/redoc` even in production if `true` |
| `LOG_LEVEL` | string | `"INFO"` | `DEBUG \| INFO \| WARNING \| ERROR \| CRITICAL` |
| `HOST` | string | `"0.0.0.0"` | Server bind host |
| `PORT` | integer | `8000` | Server bind port |
| `CORS_ORIGINS` | list/csv | `localhost:3000,8000` | Allowed origins; wildcard `"*"` is rejected in `APP_ENV=production` |

---

## 2. Authentication, OIDC/JWT & RBAC

| Variable | Type | Default | Description |
|---|---|---|---|
| `AUTH_MODE` | string | `"jwt"` | `jwt \| oidc \| dev` (`dev` forbidden in `APP_ENV=production`) |
| `AUTH_DEV_BYPASS_ENABLED` | boolean | `false` | Must be `true` alongside `AUTH_MODE=dev` for local unauthenticated dev |
| `AUTH_DEV_USER_ID` | string | `"dev-operator"` | Subject used when dev bypass is active |
| `AUTH_DEV_TENANT_ID` | string | `"default"` | Tenant used when dev bypass is active |
| `AUTH_DEV_ROLE` | string | `"admin"` | `admin \| operator` when dev bypass is active |
| `AUTH_COOKIE_NAME` | string | `"orch_access_token"` | HTTPOnly cookie name for BFF token forwarding |
| `JWT_SECRET_KEY` | secret | `""` | HS256/384/512 key (`>= 32` chars enforced in `APP_ENV=production`) |
| `JWT_PUBLIC_KEY` | secret | `""` | Optional PEM public key for `RS256`/`ES256`/`EdDSA` |
| `JWT_ALGORITHMS` | list/csv | `["HS256"]` | Allowed algorithms (`"none"` is rejected) |
| `JWT_ISSUER` / `JWT_AUDIENCE` | string | `""` | Optional expected `iss` / `aud` claims |
| `OIDC_ISSUER` / `OIDC_AUDIENCE` | string | `""` | Required when `AUTH_MODE=oidc` in production |
| `OIDC_JWKS_URL` | string | `""` | Optional explicit JWKS URI overriding discovery |
| `AUTH_JWKS_CACHE_TTL_SECONDS` | integer | `300` | JWKS cache TTL in seconds |
| `JWT_REQUIRE_JTI` | boolean | `false` | Require non-empty `jti` claim on JWT/OIDC tokens |
| `REVOCATION_ENABLED` | boolean | `true` | Enable SHA-256 access-token revocation checks |
| `REVOCATION_FAIL_CLOSED` | boolean | `true` | Reject tokens (`401`) if revocation storage fails |
| `REVOCATION_DEFAULT_TTL_SECONDS` | integer | `3600` | Fallback revocation TTL when token lacks `exp` |
| `SECURITY_STORAGE_BACKEND` | string | `"auto"` | `auto \| redis \| postgres \| memory` (`memory` forbidden in `production`) |
| `SECURITY_REDIS_TIMEOUT_SECONDS` | float | `1.5` | Socket connect/read timeout for `RedisSecurityStore` |
| `RATE_LIMIT_ENABLED` | boolean | `true` | Enable IP / pre-auth shield / per-user tiered rate limiting |
| `RATE_LIMIT_WINDOW_SECONDS` | integer | `60` | Fixed window duration in seconds |
| `RATE_LIMIT_DEFAULT_REQUESTS` | integer | `120` | Requests per window for `global` tier |
| `RATE_LIMIT_ORCHESTRATION_REQUESTS` | integer | `60` | Requests per window for `/orchestration` and `/agent` |
| `RATE_LIMIT_UPLOAD_REQUESTS` | integer | `30` | Requests per window for mutating `/knowledge/documents*` |
| `RATE_LIMIT_AUTH_REQUESTS` | integer | `30` | Requests per window for `/api/v1/auth/*` |
| `RATE_LIMIT_ADMIN_MULTIPLIER` | float | `2.0` | Quota multiplier for `Admin` callers and `ip_shield` ceiling |
| `RATE_LIMIT_FAIL_CLOSED` | boolean | `false` | Return `503` instead of failing open when limiter storage errors |
| `TRUSTED_PROXY_CIDRS` | list/csv | `[]` | Trusted reverse-proxy CIDRs for right-to-left `X-Forwarded-For` parsing |

---

## 3. PostgreSQL Checkpointer & Redis

| Variable | Type | Default | Description |
|---|---|---|---|
| `CHECKPOINT_BACKEND` | string | `"postgres"` | `postgres` (durable `AsyncPostgresSaver`) or `memory` (ephemeral `MemorySaver`) |
| `POSTGRES_SERVER` | string | `"localhost"` | PostgreSQL hostname |
| `POSTGRES_PORT` | integer | `5432` | PostgreSQL port |
| `POSTGRES_DB` | string | `"orchestrator_db"` | Database name |
| `POSTGRES_USER` | string | `"postgres"` | Database user |
| `POSTGRES_PASSWORD` | secret | `"changeme_in_production"` | Percent-encoded automatically when assembling DSN; weak defaults rejected in `production` |
| `DATABASE_URL` | secret | `""` | Optional explicit DSN overriding component assembly; weak passwords rejected in `production` |
| `REDIS_HOST` / `REDIS_PORT` / `REDIS_URL` | string | `localhost` / `6379` | Backs `RedisSecurityStore` (`SECURITY_STORAGE_BACKEND=auto\|redis`); marked `non_critical` on `/api/v1/health` |

---

## 4. LLM Providers, Agents & Tools

Provider and model selection are controlled exclusively through environment variables / `.env` via `Settings` (`@lru_cache` on `get_settings()`). Changing any LLM or embedding setting requires **restarting the backend process**. Note also that `docker-compose.yml` does **not** forward these variables automatically to the `backend` container unless explicitly added via `env_file` or `environment`.

- **Mandatory vs Optional**: `LLM_PROVIDER` defaults to `"openrouter"` (**no automatic fallback to `"mock"`**). Unless `LLM_PROVIDER=mock`, the matching `<PROVIDER>_API_KEY` is **mandatory** (missing keys raise `ValueError` and return `503 Service Unavailable` on agent/orchestration/HITL endpoints). `<PROVIDER>_MODEL` is **optional** and uses the defaults below.
- **SDK Dependencies**: `openrouter`, `groq`, and `openai` use `AsyncOpenAI` (`openai>=1.14.0,<2.0.0`); `gemini` uses `google-genai>=2.23.0`. Both packages are included in `requirements.txt` and `pyproject.toml`.
- **Base URLs & Timeouts**: `openrouter` (`https://openrouter.ai/api/v1`) and `groq` (`https://api.groq.com/openai/v1`) hardcode their base URLs in the provider adapters; `openai` and `gemini` use SDK defaults. No configurable LLM base URL or LLM request timeout environment variable is exposed in `Settings`.
- **Unused Legacy Fields**: `ANTHROPIC_API_KEY` and `GOOGLE_API_KEY` exist in `Settings` and `.env.example` as unused legacy fields — there is **no** standalone `anthropic` provider (route Claude models through `LLM_PROVIDER=openrouter`), and `GeminiLLMProvider` / `GET /api/v1/llm/providers` check **`GEMINI_API_KEY` only** (even though `/api/v1/health` checks `gemini_api_key or google_api_key`).

| Variable | Type | Default | Description |
|---|---|---|---|
| `LLM_PROVIDER` | string | `"openrouter"` | `openrouter \| gemini \| groq \| mock \| openai` |
| `OPENROUTER_API_KEY` / `OPENROUTER_MODEL` | string | `""` / `"openrouter/free"` | OpenRouter credentials & model |
| `GEMINI_API_KEY` / `GEMINI_MODEL` | string | `""` / `"gemini-2.5-flash"` | Google Gemini credentials & model |
| `GROQ_API_KEY` / `GROQ_MODEL` | string | `""` / `"llama-3.3-70b-versatile"` | Groq credentials & model |
| `OPENAI_API_KEY` / `OPENAI_MODEL` | string | `""` / `"gpt-4o-mini"` | OpenAI credentials & model |
| `OPENAI_API_KEY` / `OPENAI_MODEL` | string | `""` / `"gpt-4o-mini"` | OpenAI credentials (also used by `RAG_EMBEDDING_PROVIDER=openai`) & model |
| `ANTHROPIC_API_KEY` / `GOOGLE_API_KEY` | string | `""` / `""` | Unused legacy fields (not read by `get_llm_provider()`) |
| `AGENT_MAX_ITERATIONS` | integer | `5` | Max iterations in `ToolCallingAgent` |
| `TOOL_HTTP_TIMEOUT` | float | `10.0` | `SafeHTTPGetTool` HTTP timeout (seconds) |
| `TOOL_EXECUTION_TIMEOUT` | float | `30.0` | Generic `ToolRegistry` per-call timeout (seconds) |
| `TOOL_HTTP_MAX_SIZE_BYTES` | integer | `100000` | Max streamed response size for `http_get` |
| `ALLOWED_HTTP_DOMAINS` | list/csv | `httpbin.org,api.github.com` | Domain allowlist for `SafeHTTPGetTool` |
| `MAX_TOOL_CALLS_PER_RUN` | integer | `10` | Per-run tool call budget (`1..1000`) |
| `TOOL_FAILURE_DISABLE_THRESHOLD` | integer | `3` | Consecutive failures before disabling tool in run (`1..100`) |
| `TOOL_MAX_INPUT_SIZE_BYTES` / `TOOL_MAX_OUTPUT_SIZE_BYTES` | integer | `65536` / `1000000` | Tool JSON payload size limits |

---

## 5. MCP, RAG, Memory, HITL & Observability

| Variable | Type | Default | Description |
|---|---|---|---|
| `MCP_ENABLED` | boolean | `false` | Enable MCP subsystem initialization |
| `MCP_LOCAL_SERVER_ENABLED` / `MCP_LOCAL_SERVER_NAME` | bool / str | `true` / `"local"` | Local FastMCP server config |
| `MCP_ALLOWED_TOOLS` | list/csv | `mcp.local.calculator,mcp.local.text_stats` | Approved MCP tool allowlist |
| `RAG_ENABLED` | boolean | `true` | Enable RAG endpoints & `KnowledgeSearchTool` |
| `RAG_PERSIST_DIRECTORY` / `RAG_COLLECTION_NAME` | str | `"./data/chroma"` / `"knowledge_base"` | Chroma RAG storage path & collection |
| `RAG_CHUNK_SIZE` / `RAG_CHUNK_OVERLAP` / `RAG_DEFAULT_TOP_K` | int | `800` / `150` / `5` | Chunking & retrieval defaults |
| `RAG_HYBRID_ALPHA` | float | `0.6` | Dense vs BM25 RRF weight (`0.0..1.0`) |
| `RAG_EMBEDDING_PROVIDER` | string | `"local"` | `local \| mock \| openai` |
| `RAG_EMBEDDING_PROVIDER` | string | `"local"` | `local` (384d ONNX), `mock` (64d test vectors), or `openai` (1536d, requires `OPENAI_API_KEY`); configured independently of `LLM_PROVIDER` (switching dimensions requires clean Chroma directories or re-ingestion) |
| `RAG_MAX_FILE_SIZE_BYTES` | integer | `10000000` | Max multipart upload bytes (`10 MB`) |
| `MEMORY_ENABLED` | boolean | `true` | Enable long-term semantic memory |
| `MEMORY_PERSIST_DIRECTORY` / `MEMORY_COLLECTION_NAME` | str | `"./data/chroma_memory"` / `"agent_memory"` | Chroma memory storage path & collection |
| `MEMORY_DEFAULT_TOP_K` / `MEMORY_SIMILARITY_THRESHOLD` | int / float | `3` / `0.0` | Memory retrieval settings |
| `MEMORY_CONSOLIDATION_THRESHOLD` | float | `0.90` | Cosine threshold for duplicate memory merging |
| `MEMORY_DEFAULT_TTL_SECONDS` | int/null | `None` | Optional memory TTL in seconds |
| `HITL_ENABLED` / `HITL_CONFIDENCE_THRESHOLD` / `HITL_MAX_SPECIALIST_RETRIES` | bool/float/int | `true` / `0.65` / `2` | HITL escalation policy settings |
| `TELEMETRY_ENABLED` | boolean | `true` | Enable OpenTelemetry instrumentation |
| `TELEMETRY_SERVICE_NAME` | string | `"multi-agent-orchestrator"` | OTel `service.name` resource attribute |
| `TELEMETRY_EXPORTER` | string | `"memory"` | `memory \| console \| none` (external OTLP is not implemented) |
| `TELEMETRY_RECORD_PAYLOADS` | boolean | `false` | Forced `false` in `APP_ENV=production` |
| `TELEMETRY_MAX_IN_MEMORY_SPANS` | integer | `500` | Bounded FIFO capacity for `memory` exporter |
