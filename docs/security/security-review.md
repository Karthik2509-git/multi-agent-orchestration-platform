# Security Review, Threat Model & Auth/RBAC Architecture

**Review Date:** 2026-11-26
**Branch:** `feature/final-verification-deployment-readiness`
**Scope:** Application, API, Agent/Tool, HTTP SSRF, MCP, HITL, Upload, Container Hardening (Phase E), and Authentication, RBAC & Resource Ownership (Phase E.1).

---

## 1. Threat Model & Implemented Controls

| Threat / Risk Area | Implemented Control | Primary Files | Residual Risk |
|---|---|---|---|
| **Unauthenticated Access & Privilege Escalation** | Fail-closed `AUTH_MODE="jwt"` / `"oidc"` via PyJWT (`HS256`–`EdDSA`, rejecting `alg=none`, validating signature, `iss`, `aud`, `exp`, `nbf`, `sub`); supports `Authorization: Bearer` and HTTPOnly BFF cookie (`AUTH_COOKIE_NAME`); deny-by-default RBAC (`Admin` vs `Operator` across 18 `Permission` grants); dev bypass blocked in `APP_ENV=production`. | `src/app/auth/{models,providers,dependencies}.py`, `src/app/core/config.py`, `src/app/main.py` | Stateless JWT revocation prior to short token expiry relies on short access-token TTLs and OIDC provider controls; API rate limiting remains external (ALB/WAF). |
| **Cross-User & Cross-Tenant Data Access** | `OwnershipService` records `(resource_type, resource_id, owner_id, tenant_id)` in PostgreSQL `resource_ownership` (or in-memory test map); Chroma documents and memories store `owner_id`/`tenant_id` metadata; `/orchestration/*`, `/hitl/*`, `/knowledge/*`, and `/memory/*` enforce tenant & owner checks backend-side. | `src/app/auth/ownership.py`, `src/app/api/v1/endpoints/{orchestration,hitl,knowledge,memory}.py`, `src/app/memory/stores/chroma_memory_store.py`, `src/app/rag/chroma_store.py` | Existing dev-mode tests running with `auth_dev_role="admin"` intentionally operate as single-tenant local admin for fixture simplicity. |
| **Tool & MCP RBAC Bypass** | Endpoints propagate `AuthenticatedUser.permissions` into `ToolExecutionContext(enforce_permissions=True)`; `ToolRegistry.execute()` blocks `mcp` tools without `mcp:execute` and `requires_sensitive_permission` tools (`http_get`) without `tool:sensitive` before budget reservation. | `src/app/tools/{base,execution_context,http_tool,registry}.py`, `src/app/services/{agent_service,orchestration_service}.py` | Future custom tools that access external/sensitive resources must opt into `requires_sensitive_permission = True`. |
| **Oversized File Upload / OOM DoS** | Pre-stream filename & extension validation; bounded `64 KB` chunked streaming read capped at `RAG_MAX_FILE_SIZE_BYTES` (returns `413` before full buffering); PDF `%PDF-` magic signature verification; path traversal rejection (`..`, `\x00`, dir stripping). | `src/app/api/v1/endpoints/knowledge.py`, `src/app/rag/ingestion.py` | Maliciously crafted valid PDFs with complex compressed streams could still consume CPU in `pypdf`. |
| **Sensitive Detail Leakage in HTTP Errors** | HTTP `500` handlers and `OrchestrationRunResponse` error paths log full tracebacks server-side and return generic sanitized error messages (never echoing `str(exc)` DB URLs or secrets). | `src/app/api/v1/endpoints/{agent,orchestration,hitl,knowledge,memory}.py`, `src/app/services/orchestration_service.py` | Validation `400`/`422`/`503` errors return sanitized validation text (e.g., missing API key env var name). |
| **Runaway Agent Loops & Hung Tools** | `ToolExecutionContext` wired on both `/api/v1/orchestration/run` and `/api/v1/agent/run` (`MAX_TOOL_CALLS_PER_RUN=10`, `TOOL_FAILURE_DISABLE_THRESHOLD=3`); `ToolRegistry` enforces `TOOL_EXECUTION_TIMEOUT=30.0s` via `asyncio.wait_for`. | `src/app/services/agent_service.py`, `src/app/services/orchestration_service.py`, `src/app/tools/registry.py` | Per-run limits do not replace API-level rate limiting across concurrent client requests. |
| **Arbitrary Code / Shell Execution** | No shell tool or Python sandbox exists; `CodeAgent` is strictly non-executing; `CalculatorTool` and `mcp/servers/local_tools.py` share a bounded AST evaluator blocking `eval`, `exec`, bool constants, >300-char expressions, and giant exponents (`abs(y) > 1000` or `x > 10000 and y > 100`). | `src/app/agents/code_agent.py`, `src/app/tools/calculator.py`, `src/app/mcp/servers/local_tools.py` | None in the backend execution path; generated code returned to clients should still be reviewed before manual execution. |
| **SSRF & TOCTOU DNS Rebinding** | `SafeHTTPGetTool` enforces domain allowlist (`ALLOWED_HTTP_DOMAINS`), rejects embedded credentials and control chars, offloads DNS via `asyncio.to_thread(socket.getaddrinfo)`, blocks private/loopback/link-local/multicast/reserved/IPv4-mapped IPv6 IPs, disables redirects (`follow_redirects=False`), pins the validated IP with explicit `Host` + `sni_hostname`, and caps response bodies (`100 KB`). | `src/app/tools/http_tool.py`, `src/app/tools/guardrails.py` | Allowlisted external domains that host user-controlled content remain reachable as intended; non-HTTP custom tools require their own validation. |
| **HITL State Bypass & Duplicate Approvals** | `HITLService.resume_thread()` verifies thread ownership (`403`), existence (`404`), active pending interrupt (`409` on duplicate/completed resume), optional `interrupt_id` match (`409` on mismatch), `hitl:takeover` permission for `take_over`, and wires `HITL_ENABLED`, `HITL_CONFIDENCE_THRESHOLD`, and `HITL_MAX_SPECIALIST_RETRIES`. | `src/app/hitl/service.py`, `src/app/hitl/policies.py`, `src/app/api/v1/endpoints/hitl.py` | Operator access remains scoped to owned threads within the tenant. |
| **Untrusted MCP Arguments & Outputs** | `MCPToolRegistry` filters tools through `MCP_ALLOWED_TOOLS` and rejects native tool name collisions; `ToolGuardrails` rejects undeclared extra arguments (`additionalProperties`), enforces payload caps (`64 KB` in / `1 MB` out), and validates JSON serializability on outputs. | `src/app/mcp/registry.py`, `src/app/tools/guardrails.py`, `src/app/tools/registry.py` | External MCP servers added in future deployments run outside this repo's process and must be treated as semi-trusted. |
| **Container & DB Credential Risks** | Non-root UID/GID `10001`, `no-new-privileges:true`, DB/Redis bound to `127.0.0.1` (or unexposed in `docker-compose.prod.yml`), URL-encoded DSN assembly (`quote_plus`), production check rejecting default passwords, `CORS_ORIGINS="*"`, and dev auth bypass. | `Dockerfile`, `docker-compose.yml`, `docker-compose.prod.yml`, `src/app/core/config.py` | Live Docker runtime verification remains pending Docker Desktop availability. |

---

## 2. Prompt Injection Posture & Residual Risks

> **Explicit Security Boundary:** This platform does **NOT** claim complete protection against semantic prompt injection or jailbreaks.

* **Why Keyword Blacklists Are Excluded:** `ToolGuardrails` intentionally omits regex/keyword prompt-injection filters (which are trivially bypassed and create false positives on legitimate security/system documentation).
* **Residual Risks:**
  1. **Indirect Prompt Injection:** Uploaded `.txt`/`.md`/`.pdf` documents or responses from allowlisted `http_get` domains could contain adversarial instructions aimed at influencing LLM summaries or routing.
  2. **Model Non-Determinism:** Live LLM providers may still produce unwanted text or attempt invalid tool calls when exposed to adversarial inputs.
* **Defense-in-Depth Mitigations:**
  * **Blast-Radius Containment:** Even if an LLM is steered by injected text, it cannot run shell commands, read local files, reach private/metadata IPs, bypass `ToolGuardrails` schemas, exceed `MAX_TOOL_CALLS_PER_RUN`, or bypass `EscalationPolicy` HITL gates for flagged sensitive operations.

---

## 3. Implemented Authentication, RBAC & Ownership Architecture (Phase E.1)

The platform implements fail-closed authentication, role-based access control (RBAC), and backend resource ownership isolation across `src/app/auth/` and all protected `/api/v1/*` endpoints.

### 3.1 Token Validation & Next.js BFF Compatibility

- **Fail-Closed Defaults:** `AUTH_MODE` defaults to `"jwt"`. Both `"jwt"` and `"oidc"` modes reject missing, malformed, expired, not-before-invalid, `alg=none`, wrong-issuer, wrong-audience, or signature-invalid tokens with `HTTP 401`, and reject tokens with empty roles/permissions with `HTTP 403`.
- **OIDC & Static JWT Support:** `OIDCJWTValidator` (`src/app/auth/providers.py`) validates static keys (`HS256`/`HS384`/`HS512` via `JWT_SECRET_KEY`, or `RS256`/`ES256`/`EdDSA` via `JWT_PUBLIC_KEY`) as well as OIDC `.well-known/openid-configuration` discovery and TTL-cached JWKS asymmetric keys (`AUTH_JWKS_CACHE_TTL_SECONDS`).
- **Next.js BFF Integration:** FastAPI extracts JWTs from either `Authorization: Bearer <token>` or the configurable HTTPOnly cookie (`AUTH_COOKIE_NAME`, default `orch_access_token`), allowing a future Next.js BFF to terminate OIDC/OAuth sessions safely without exposing tokens to browser JavaScript.
- **Development Bypass Guardrails:** `AUTH_MODE="dev"` additionally requires `AUTH_DEV_BYPASS_ENABLED=true` and is hard-blocked by both Pydantic validation and `Settings.validate_production_startup()` whenever `APP_ENV="production"`.

### 3.2 Implemented Roles & Permission Matrix

| Capability / Endpoint | Public / Auth | `Operator` | `Admin` |
|---|---|---|---|
| `GET /health`, `GET /api/v1/health` | Public (Liveness/Readiness) | Allowed | Allowed |
| `POST /api/v1/agent/run` (`agent:run`) | Authenticated | Allowed (no sensitive/MCP tools unless granted) | Allowed |
| `POST /api/v1/orchestration/run` (`orchestration:run`) | Authenticated | Allowed (owner-bound threads & memory) | Allowed (tenant scope) |
| `POST /api/v1/orchestration/replay` (`orchestration:replay`) | Authenticated | Denied (`403`) | Allowed (tenant scope) |
| `GET /api/v1/hitl/pending/{thread_id}` (`hitl:inspect`) | Authenticated | Owner-only (`403` otherwise) | Allowed (tenant scope) |
| `POST /api/v1/hitl/resume/{thread_id}` (`hitl:decide` / `hitl:takeover`) | Authenticated | Owner-only (`approve`/`reject`/`modify`; `take_over` -> `403`) | Allowed including `take_over` (tenant scope) |
| `GET /api/v1/knowledge/documents`, `POST /knowledge/search`, `POST /knowledge/query`, `GET /knowledge/stats` (`knowledge:read`) | Authenticated | Owner & tenant scoped | Tenant scoped |
| `POST /api/v1/knowledge/documents*`, `DELETE /api/v1/knowledge/documents/{id}` (`knowledge:write` / `knowledge:delete`) | Authenticated | Denied (`403`) | Allowed (tenant scope) |
| `POST /api/v1/memory`, `GET/DELETE /api/v1/memory/{id}`, `GET /api/v1/memory`, `POST /memory/search`, `GET /memory/stats` | Authenticated | Owner & tenant scoped | Tenant scoped (`consolidate` denied to Operator) |
| `POST /api/v1/memory/consolidate` (`memory:consolidate`) | Authenticated | Denied (`403`) | Allowed |
| `GET /api/v1/mcp/*` (`mcp:read`), `GET /api/v1/llm/providers` (`system:read`) | Authenticated | Allowed (status/discovery only) | Allowed |

### 3.3 Ownership, Tenant Isolation & Sensitive Tool Enforcement

1. **PostgreSQL & Metadata Ownership:** `OwnershipService` (`src/app/auth/ownership.py`) persists `(resource_type, resource_id, owner_id, tenant_id)` in the `resource_ownership` PostgreSQL table (with an in-memory map fallback in `memory` test mode). Document chunks (`ChromaVectorStore`) and semantic memories (`ChromaMemoryStore`) stamp `owner_id` and `tenant_id` metadata directly for scoped filtering.
2. **Backend Enforcement:** Ownership and tenant boundaries are enforced exclusively on verified JWT/OIDC identity claims before executing mutations, retrievals, replays, or HITL approvals.
3. **Sensitive Tool Authorization:** `ToolRegistry.execute()` checks `ToolExecutionContext.enforce_permissions` before reserving budgets, requiring `mcp:execute` for `mcp` tools and `tool:sensitive` for tools marked `requires_sensitive_permission = True` (`SafeHTTPGetTool`).

---

## 4. Security Verification & Test Coverage

Security controls are verified offline via automated regression tests across:
- `tests/test_auth_and_ownership.py` (default fail-closed `401` across all protected endpoints while keeping `/health` and `/api/v1/health` public, HS256 & HTTPOnly cookie verification, OIDC discovery + RS256 JWKS verification, rejection of expired/tampered/wrong-issuer/wrong-audience/`alg=none` tokens, empty-role `403` deny-by-default, `Admin` vs `Operator` RBAC across endpoints and `ToolRegistry`, cross-user and cross-tenant isolation across HITL, replay, memory, and knowledge, dev-bypass gates, and production startup validation)
- `tests/test_security_hardening.py` (streaming upload size cap, path traversal & fake PDF rejection, 500 error sanitization, single-agent `ToolExecutionContext` budget enforcement, generic tool timeout, SSRF credentials/IPv4-mapped IPv6/DNS-pinning, HITL `404`/`409` duplicate & `interrupt_id` guards, MCP schema unknown-arg rejection, AST DoS blocking, prompt-injected document containment)
- `tests/test_http_tool.py` (domain allowlist, private IP blocking, DNS rebinding, redirect non-following, body truncation)
- `tests/test_calculator.py` (AST operator allowlist, `eval`/`exec` blocking, exponent bounds)
- `tests/test_tool_guardrails.py` (payload limits, schema validation, output serialization/size limits, non-heuristic validation)
- `tests/test_hitl_api.py`, `tests/test_hitl_workflow.py`, `tests/test_hitl_policies.py`
- `tests/test_mcp_registry.py`, `tests/test_mcp_client.py`, `tests/test_mcp_tool_integration.py`
- `tests/test_production_config.py`, `tests/test_persistence_reliability.py`
