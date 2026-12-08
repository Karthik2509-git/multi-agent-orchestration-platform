# Platform Security Model & Defense-in-Depth

The platform is designed with a defense-in-depth posture centered on **defensive execution boundaries, structural guardrails, and deterministic blast radius containment**.

> **Important Boundary Clarification**: The structural guardrails, payload ceilings, authentication/RBAC controls, and tool filters implemented in this platform provide structural and operational isolation. They **do not** constitute a semantic prompt-injection classifier or an AI firewall, and the platform does not claim formal security certification. See [security-review.md](file:///c:/Users/KARTHIK%20V/OneDrive/Desktop/multi-agent-orchestration-platform/docs/security/security-review.md) for the full threat model, residual risks, and Auth/RBAC architecture.

---

## 1. Network & Tool Security Controls

### 1.1 SSRF & DNS-Rebinding Protection (`SafeHTTPGetTool`)
External HTTP requests initiated by agents (`src/app/tools/http_tool.py`) are guarded against Server-Side Request Forgery (SSRF) and DNS rebinding attacks:
- **IP Range Validation**: Hostnames are resolved off the event loop via `asyncio.to_thread(socket.getaddrinfo, ...)` and every resolved IP is validated using Python's `ipaddress` library. Requests are aborted if any IP (including IPv4-mapped IPv6 addresses) falls within private (`10.0.0.0/8`, `172.16.0.0/12`, `192.168.0.0/16`), loopback (`127.0.0.0/8`, `::1`), link-local/cloud metadata (`169.254.0.0/16`, `fe80::/10`), multicast, reserved, or unspecified ranges.
- **TOCTOU DNS-Pinning**: Connections target the validated IP directly with explicit `Host` headers and HTTPS `sni_hostname` extension so `httpx` does not perform a second DNS lookup after validation.
- **Domain Allowlisting & URL Hygiene**: Only hosts matching `ALLOWED_HTTP_DOMAINS` (`httpbin.org`, `api.github.com`) are permitted; embedded URL credentials (`user:pass@`), non-HTTP/HTTPS schemes, and control characters are rejected.
- **Redirect Disablement & Response Cap**: `follow_redirects=False` blocks open-redirect SSRF bypasses, and streamed responses are capped at `TOOL_HTTP_MAX_SIZE_BYTES` (default `100,000` bytes).

### 1.2 AST Arithmetic Parser (`CalculatorTool` & Local MCP Calculator)
Arithmetic evaluation (`src/app/tools/calculator.py`, shared with `src/app/mcp/servers/local_tools.py`) uses Python's `ast` module:
- Avoids `eval()` and `exec()`, allowing only numeric `int`/`float` constants (rejecting `bool`) and arithmetic operators (`+`, `-`, `*`, `/`, `//`, `%`, `**`).
- Strictly rejects function calls, identifiers, imports, attribute access, and assignments.
- Caps expression length (`<= 300` chars) and exponentiation (`abs(exponent) <= 1000`, and rejects `base > 10000` with `exponent > 100`) to prevent CPU/memory exhaustion.

### 1.3 Code Agent Non-Execution Guarantee
`CodeAgent` (`src/app/agents/code_agent.py`) is strictly a static authoring and review persona:
- Generated code is returned as text in graph state.
- **Zero-Execution Policy**: The platform contains no Python execution sandbox, subprocess runner, or shell execution tool.

---

## 2. Execution Guardrails, Uploads & Error Hygiene

### 2.1 Tool Budget, Timeouts & Run-Scoped Failure Isolation
- **Call Budget Ceiling**: `MAX_TOOL_CALLS_PER_RUN` (default `10`) is enforced across both multi-agent orchestration (`/api/v1/orchestration/run`) and single-agent runs (`/api/v1/agent/run`) via `ToolExecutionContext`.
- **Consecutive-Failure Disablement**: After `TOOL_FAILURE_DISABLE_THRESHOLD` (`3`) consecutive failures on a tool, that tool is disabled for the remainder of the run; any successful call resets its failure streak.
- **Generic Tool Timeout**: `ToolRegistry.execute()` enforces `TOOL_EXECUTION_TIMEOUT` (default `30.0s`) via `asyncio.wait_for`.
- **Structural Payload Guardrails**: `ToolGuardrails` enforces schema conformity (rejecting undeclared parameters unless `additionalProperties: true`), `TOOL_MAX_INPUT_SIZE_BYTES` (`65,536` bytes), and rejects tool outputs exceeding `TOOL_MAX_OUTPUT_SIZE_BYTES` (`1,000,000` bytes) or failing JSON serialization.

### 2.2 Bounded File Upload & Sanitization
- Multipart uploads (`/api/v1/knowledge/documents/upload`) validate filename hygiene (rejecting `..` path traversal and null bytes) and supported extensions (`.txt`, `.md`, `.pdf`, `.markdown`, `.json`, `.csv`) before reading upload bytes.
- Streams are read in `64 KB` chunks and aborted with `HTTP 413` as soon as `RAG_MAX_FILE_SIZE_BYTES` (`10,000,000` bytes) is exceeded; `.pdf` uploads also verify the `%PDF-` signature.

### 2.3 Replay, HITL State Integrity & Error Sanitization
- `ReplayRequest` and `MockToolResult` validate thread IDs, model/route overrides against allowlists, JSON serializability, and `64 KB` payload limits (`ToolGuardrails` also validates outputs).
- `HITLService.resume_thread()` verifies thread existence (`404`), active pending interrupt (`409` on duplicate/completed resume), and optional `interrupt_id` matching (`409`).
- API HTTP `500` responses log full errors server-side and return generic sanitized messages to clients without raw exception strings.

---

## 3. Data Protection, Memory Isolation & Container Controls

- **MCP Controls**: `MCPToolRegistry` filters tools via `MCP_ALLOWED_TOOLS`, rejects native tool collisions, and executes all calls through `ToolRegistry` guardrails.
- **Semantic Memory Scope Isolation**: Long-term memories in Chroma (`agent_memory`) are filtered by `scope_id` (`ChromaMemoryStore`), preventing cross-scope retrieval leakage across tested isolation scenarios.
- **Credential & Telemetry Hygiene**: Production settings validation (`src/app/core/config.py`) rejects insecure placeholder passwords in both `POSTGRES_PASSWORD` and `DATABASE_URL`, forces `TELEMETRY_RECORD_PAYLOADS=false` in production, and `src/app/observability/redaction.py` strips credential keys and raw prompt payloads from OpenTelemetry spans.
- **Container Hardening**: `Dockerfile` runs as non-root `appuser` (`UID/GID 10001`), and Compose configurations enforce `no-new-privileges:true` and non-public database/Redis bindings.

---

## 4. Authentication, RBAC & Ownership Isolation (Phase E.1)

- **Fail-Closed Identity Verification (`src/app/auth/`)**: All `/api/v1/*` operational endpoints require verified JWT or OIDC tokens (`AUTH_MODE=jwt` default, or `oidc` with discovery + cached JWKS) supplied via `Authorization: Bearer` or HTTPOnly cookie (`AUTH_COOKIE_NAME`), leaving only `/health` and `/api/v1/health` public for container probes.
- **Role-Based Access Control**: Supports `Admin` and `Operator` roles mapped onto granular `Permission` grants (`agent:run`, `orchestration:run`, `orchestration:replay`, `knowledge:*`, `memory:*`, `hitl:*`, `mcp:*`, `system:read`, `tool:sensitive`).
- **Backend Resource Ownership**: Threads, execution replay sources, HITL approvals, uploaded knowledge documents, and semantic memories track `owner_id` and `tenant_id` in PostgreSQL (`resource_ownership`) and Chroma metadata, blocking cross-user and cross-tenant access (`403`).
- **Tool Authorization Enforcement**: `ToolRegistry.execute()` enforces `ToolExecutionContext` permissions (`mcp:execute` and `tool:sensitive`) so autonomous agent runs and replays cannot bypass endpoint RBAC.
- **Production Boot Protections**: `Settings` and `lifespan()` refuse `APP_ENV=production` startup if `AUTH_MODE=dev`, `AUTH_DEV_BYPASS_ENABLED=true`, wildcard `CORS_ORIGINS=*`, `<32`-char `JWT_SECRET_KEY`, missing JWT/OIDC verification keys, or `SECURITY_STORAGE_BACKEND=memory` (when revocation/rate limiting is enabled) are configured.
- **JWT Access-Token Revocation (`Phase K` / hardened `Phase K.1`)**: `TokenRevocationService` (`src/app/auth/revocation.py`) hashes token identifiers (`sha256("jti:<iss>:<jti>")`, falling back to `sha256("tok:<raw>")` unless `JWT_REQUIRE_JTI=true`) without storing raw JWTs, writes revocation keys with TTL matching token `exp`, enforces `REVOCATION_FAIL_CLOSED=true` by default, and exposes `POST /api/v1/auth/revoke` (validating non-blank `jti`, defaulting explicit Admin `issuer` to the active configured issuer, and returning `503` on storage write failure). `_get_token_validator()` keys validator caches on all revocation and `jti` policy flags to prevent stale policy reuse.
- **Tiered API Rate Limiting (`Phase K` / hardened `Phase K.1`)**: `RateLimiterService` (`src/app/security/rate_limit.py`) applies non-overlapping bucket accounting:
  - Unauthenticated requests (no token) consume `rl:<tier>:ip:<hash(ip)>` at `base_limit` in middleware (`src/app/main.py`).
  - Requests presenting credentials encounter an intentional outer pre-auth IP flood/JWKS shield (`rl:<tier>:ip_shield:<hash(ip)>` scaled by `max(1.0, RATE_LIMIT_ADMIN_MULTIPLIER)`) in middleware; failed authentication charges `rl:<tier>:ip:<hash(ip)>` at `base_limit`, while valid callers consume only `rl:<tier>:user:<hash(user_id)>` with `RATE_LIMIT_ADMIN_MULTIPLIER` (never double-counting the same bucket or silently nullifying Admin multipliers from a single IP).
  - Tiers cover `global`, `orchestration`, `upload` (`POST`/`PUT`/`PATCH` `/api/v1/knowledge/documents*`), and `auth`. Breaches return `HTTP 429` with `Retry-After` and `X-RateLimit-*` headers; fail-closed limiter outages return `HTTP 503` (`Retry-After`). `extract_client_ip()` unwraps IPv4-mapped IPv6 addresses and ignores `X-Forwarded-For` unless the peer belongs to `TRUSTED_PROXY_CIDRS` (aborted safely on malformed hops).
- **Shared Security Storage**: `SecurityStorageBackend` (`src/app/security/storage.py`) supports `RedisSecurityStore` (async RESP2 TCP over `redis://` or TLS `rediss://`, strict RESP frame/type validation, self-healing Lua TTLs, bounded timeouts), `PostgresSecurityStore` (`psycopg` pool, single-statement SQL, indexed expiry columns `idx_revoked_tokens_expires_at` / `idx_rate_limit_counters_reset_at`, amortized expired cleanup), and `InMemorySecurityStore` (dev/testing only). `validate_production_startup()` also blocks mismatched `SECURITY_STORAGE_BACKEND=redis` without `REDIS_URL` or `postgres` without `CHECKPOINT_BACKEND=postgres`. Live Redis 7 and PostgreSQL 16 verification remain pending (`OVR-05`, `OVR-06`, `OVR-08`).
