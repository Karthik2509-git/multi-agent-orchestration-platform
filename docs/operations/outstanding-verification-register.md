# Outstanding Verification Register (Phases B–M)

**Branch:** `feature/final-verification-deployment-readiness`
**Base Commit (`main`):** `d30aae1c615ab175c9b9b5011706eb9a362705f3`
**Last Updated:** 2026-11-27 (Phase M Final Acceptance & Project Closure)

This register tracks all unverified integrations, partially verified controls, intentional unimplemented capabilities, and deferred items across Phases B–M. No item may be marked `Verified` solely from configuration checks or unit mocks.

---

## Status Legend

- **`Implemented`**: Code/configuration exists on the working branch; does not imply live verification.
- **`Partially Verified`**: Some runtime behavior verified with live tests/local substitutes, while required external infrastructure or coverage remains unverified.
- **`Verified`**: The stated verification procedure passed end-to-end with actual runtime evidence.
- **`Not Verified`**: No sufficient runtime evidence obtained yet.
- **`Not Implemented`**: The required capability or optimization does not exist yet.
- **`Blocked / External Prerequisite`**: Blocked by an external credential, environment policy, or out-of-repo infrastructure prerequisite.

---

## Summary Matrix

| ID | Item | Original Phase | Previous Status | New Status | Priority |
|---|---|---|---|---|---|
| **OVR-01** | Docker build and runtime verification | Phase C, L | `Partially Verified` | `Verified` | High |
| **OVR-02** | PostgreSQL live persistence and ownership SQL | Phases D, E.1, G, H, L | `Partially Verified` | `Verified` | High |
| **OVR-03** | Named-volume persistence and service recovery | Phases C, D, G, L | `Partially Verified` | `Verified` | High |
| **OVR-04** | Real OIDC provider integration and JWKS key rotation | Phase E.1 | `Partially Verified` | `Partially Verified` | High |
| **OVR-05** | JWT revocation strategy | Phase E.1, K, L | `Partially Verified` | `Verified` | Medium |
| **OVR-06** | Rate limiting and ingress/WAF | Phase E.1, K, L | `Partially Verified` | `Partially Verified` | High |
| **OVR-07** | External OTLP collector export | Phases F, H | `Not Implemented` | `Not Implemented` | Medium |
| **OVR-08** | Live Redis connectivity (and shared security storage) | Phases D, F, K, L | `Partially Verified` | `Verified` | Medium |
| **OVR-09** | Real LLM provider verification & live token reporting | Phases B–H | `Partially Verified` | `Partially Verified` | Medium |
| **OVR-10** | Python 3.12 benchmark & test reproducibility | Phase H, L | `Not Verified` | `Partially Verified` | High |
| **OVR-11** | ONNX cold-start vs warm inference separation | Phases C, H | `Partially Verified` | `Partially Verified` | Medium |
| **OVR-12** | HTTP client pooling, RAG BM25 scaling & concurrency bottlenecks | Phases A (`AUD-016`), H | `Not Implemented` | `Not Implemented` | Medium |
| **OVR-13** | Remaining documentation drift reconciliation (`AUD-012`) | Phase A, J, M | `Verified` | `Verified` | Low |

---

## Detailed Register

### OVR-01: Docker Build and Runtime Verification
- **Original Phase:** Phase C (verified in Phase L)
- **Previous Status:** `Partially verified`
- **New Status:** `Verified`
- **Verification Procedure:** Start Docker Desktop (`docker desktop start`), validate Compose configs, build `Dockerfile` image, run `backend`, `postgres`, and `redis` in isolated project `phase_l_verify`, inspect non-root user (`10001:10001`), health status, `.dockerignore` exclusions, and live `/api/v1/health`.
- **Actual Result:** Docker Engine `29.6.2` and Compose `v5.3.1` built `phase_l_verify-backend` (`python:3.12-slim` with pre-warmed ONNX cache) and ran all 3 services `healthy`. `docker inspect` confirmed `10001:10001 | /app | healthy`, `/app` contained only `data` and `src` (excluding `.env`/`.git`/`.venv`/`tests`), and `GET /api/v1/health` returned `200` (`checkpointer="connected"`).
- **Evidence:** [phase-l-infrastructure-integration-report.md](phase-l-infrastructure-integration-report.md).
- **Remaining Limitation / Blocker:** Note host port `6379` was occupied by existing user container `shellguard-redis`, requiring an isolated port override (`15432`/`16379`/`18000`) during co-located host testing.
- **Dependencies & Priority:** Completed in Phase L. **Priority: High**.

### OVR-02: PostgreSQL Live Persistence and Ownership SQL
- **Original Phase:** Phases D, E.1, G, H (verified in Phase L)
- **Previous Status:** `Partially verified`
- **New Status:** `Verified`
- **Verification Procedure:** Boot PostgreSQL 16 (`postgres:16-alpine`) in isolated project `phase_l_verify`, verify `AsyncConnectionPool` checkpointer, `checkpoints`/`resource_ownership`/`revoked_tokens`/`rate_limit_counters` SQL tables and indexes, concurrent updates, transaction rollback recovery, expired cleanup, pool shutdown/reconnect, and cross-process HTTP enforcement.
- **Actual Result:** Verified live against `postgres:16-alpine` (`phase_l_postgres`, `127.0.0.1:15432`): `pg_tables`/`pg_indexes` confirmed tables + `idx_revoked_tokens_expires_at` + `idx_rate_limit_counters_reset_at`; `checkpoints` (`6` rows) and `resource_ownership` (`1` row) persisted; 12-way concurrency, rollback recovery, `cleanup_expired()`, shutdown/reconnect, and two-process Uvicorn revocation + `200`/`429` limits passed (`tests/test_phase_l_live_infra.py`). Also identified Windows `ProactorEventLoop` incompatibility with `psycopg` async pools (Linux `SelectorEventLoop` works natively; Windows requires `SelectorEventLoop`).
- **Evidence:** [phase-l-infrastructure-integration-report.md](phase-l-infrastructure-integration-report.md) & `tests/test_phase_l_live_infra.py`.
- **Remaining Limitation / Blocker:** None for PostgreSQL 16 functionality.
- **Dependencies & Priority:** Completed in Phase L. **Priority: High**.

### OVR-03: Named-Volume Persistence and Service Recovery
- **Original Phase:** Phases C, D, G (verified in Phase L)
- **Previous Status:** `Partially verified`
- **New Status:** `Verified`
- **Verification Procedure:** In isolated Compose project `phase_l_verify`, seed RAG document, orchestration checkpoint, and Redis key; run `docker compose -p phase_l_verify down` (no `-v`) followed by `up -d --wait`; restart `backend` + `redis`; verify survival across containers.
- **Actual Result:** After `down && up -d` (no `-v`), `GET /api/v1/knowledge/documents` & `POST /api/v1/knowledge/search` returned seeded data (`200 True`, `1` hit), `checkpoints` (`6` rows) and `resource_ownership` (`1` row) survived, and Redis key (`alive`) + revoked JWT rejection (`401`) survived `restart backend redis`.
- **Evidence:** [phase-l-infrastructure-integration-report.md](phase-l-infrastructure-integration-report.md).
- **Remaining Limitation / Blocker:** None.
- **Dependencies & Priority:** Completed in Phase L. **Priority: High**.

### OVR-04: Real OIDC Provider Integration and JWKS Key Rotation
- **Original Phase:** Phase E.1
- **Previous Status:** `Partially verified`
- **New Status:** `Partially verified`
- **Verification Procedure:** Verify `AUTH_MODE=oidc` discovery, JWKS retrieval, RS256 signature, issuer/audience validation, unknown `kid` rejection, TTL cache rotation, and IdP unavailability handling against live OIDC/JWKS HTTP server and external staging IdP.
- **Actual Result:** Passed live over HTTP (`Server #3`, `APP_ENV=production`) against a local ephemeral RS256 OIDC/JWKS server: `kid-1` accepted (`200`), unknown `kid` rejected (`401`), wrong `aud` rejected (`401`), `kid-1 -> kid-2` rotation succeeded (`200`) after TTL expiry, and IdP shutdown returned `401` safely. Production `/docs` disabled (`404`).
- **Evidence:** Phase I `oidc_jwks_live` JSON results (`kid1_valid=200`, `kid2_after_rotation=200`, `idp_unavailable_status=401`).
- **Remaining Limitation:** External staging IdP (Auth0/Cognito/Keycloak) and Next.js BFF HTTPOnly cookie UI flow remain unverified.
- **Dependencies & Priority:** Depends on staging OIDC IdP / BFF integration. **Priority: High**.

### OVR-05: JWT Revocation Strategy
- **Original Phase:** Phase E.1 (implemented in Phase K; audited K.1; live-verified Phase L)
- **Previous Status:** `Partially verified`
- **New Status:** `Verified`
- **Verification Procedure:** Start Redis 7 (`phase_l_redis`) & Postgres 16 (`phase_l_postgres`), mint JWT with `jti`, revoke via `POST /api/v1/auth/revoke`, restart API/Redis containers, confirm `401` across instances until `exp`, and test Redis outage fail-closed `401` + automatic recovery.
- **Actual Result:** Verified live against Redis 7 (`--requirepass`), PostgreSQL 16, two independent Uvicorn processes, and restarted Docker `phase_l_backend` + `phase_l_redis` containers (`REVOKED_TOKEN_AFTER_BACKEND_AND_REDIS_RESTART=401`, expired revocation auto-clearance `200`, Redis outage fail-closed `401` -> recovery `200`).
- **Evidence:** [phase-l-infrastructure-integration-report.md](phase-l-infrastructure-integration-report.md) & `tests/test_phase_l_live_infra.py`.
- **Remaining Limitation / Blocker:** None for application JWT/OIDC revocation against Redis 7 or PostgreSQL 16.
- **Dependencies & Priority:** Completed in Phase L. **Priority: Medium**.

### OVR-06: Rate Limiting and Ingress/WAF
- **Original Phase:** Phase E.1 (implemented in Phase K; audited K.1; live-verified Phase L)
- **Previous Status:** `Partially verified`
- **New Status:** `Partially verified`
- **Verification Procedure:** Verify tiered HTTP `429` + `Retry-After` / `X-RateLimit-*` across multiple API replicas backed by live Redis 7 and PostgreSQL 16, and test AWS ALB/API Gateway/WAF edge throttling.
- **Actual Result:** Live Phase L two-process Uvicorn HTTP tests verified cross-instance Redis 7 (`15`-way Lua atomic + `10`-request concurrent `200`/`429` split) and PostgreSQL 16 (`8`-request concurrent `200`/`429` split), plus live Redis stop -> fail-closed `503` -> start -> `200` recovery. Cloud edge WAF throttling rules remain unverified/not deployed.
- **Evidence:** [phase-l-infrastructure-integration-report.md](phase-l-infrastructure-integration-report.md) & `tests/test_phase_l_live_infra.py`.
- **Remaining Limitation / Blocker:** Cloud ingress ALB/API Gateway/WAF deployment and edge throttling tests are out-of-repo infrastructure tasks.
- **Dependencies & Priority:** Cloud ingress IaC. **Priority: High**.

### OVR-07: External OTLP Collector Export
- **Original Phase:** Phases F, H
- **Previous Status:** `Partially verified`
- **New Status:** `Not implemented`
- **Verification Procedure:** Implement `TELEMETRY_EXPORTER=otlp` with `opentelemetry-exporter-otlp-*` and verify trace/metric delivery to a live collector (Jaeger/Tempo/ADOT).
- **Actual Result:** Code inspection (`src/app/core/config.py` lines 255–265, `requirements.txt`, `src/app/observability/telemetry.py`) confirmed `TELEMETRY_EXPORTER` only accepts `memory | console | none`; OTLP exporter packages are not installed. Live Uvicorn (`Server #1`) verified console OTel span logging, `X-Execution-ID` / `X-Trace-ID` headers, and secret/JWT log redaction.
- **Evidence:** `config.py` validator, `server1_shutdown` (`otel_console_span_logged=true`, `secret_leaked_in_logs=false`, `jwt_leaked_in_logs=false`).
- **Remaining Limitation:** External collector trace/metric shipping does not exist yet; burst ASGI runs with `memory` exporter still log safe `TypeError` warnings.
- **Dependencies & Priority:** Requires OTLP exporter dependency + collector endpoint. **Priority: Medium**.

### OVR-08: Live Redis Connectivity (and Shared Security Storage)
- **Original Phase:** Phases D, F, K, K.1, L
- **Previous Status:** `Partially verified`
- **New Status:** `Verified`
- **Verification Procedure:** Start Redis 7 via Compose, exercise `AUTH`, `PING`, `SELECT`, `SET EX`, `EXISTS`, `EVAL` Lua window concurrency, TTL=-1 healing, real TTL expiry, wrong-password/TLS-mismatch errors, container restart persistence, and stop/start automatic recovery.
- **Actual Result:** Verified live against `redis:7-alpine` (`phase_l_redis` with `--requirepass`): `AUTH` + wrong-password + TLS-mismatch + closed-port checks, 15-way atomic Lua increments, TTL=-1 auto-healing, `appendonly` persistence across `restart`, and `503`/`401` -> `200` outage recovery all passed (`tests/test_phase_l_live_infra.py`).
- **Evidence:** [phase-l-infrastructure-integration-report.md](phase-l-infrastructure-integration-report.md) & `tests/test_phase_l_live_infra.py`.
- **Remaining Limitation / Blocker:** None.
- **Dependencies & Priority:** Completed in Phase L. **Priority: Medium**.

### OVR-09: Real LLM Provider Verification & Live Token Telemetry
- **Original Phase:** Phases B–H
- **Previous Status:** `Partially verified`
- **New Status:** `Partially verified`
- **Verification Procedure:** Configure scoped API key, run `/api/v1/orchestration/run` and `benchmark_runner --provider <name> --allow-real-provider --iterations 3`, verify `provider_latency_ms` and `token_usage`.
- **Actual Result:** Not executed in Phase I (per strict no-paid-LLM-API rule).
- **Evidence:** `MockLLMProvider` offline execution only.
- **Remaining Limitation:** Real external LLM latency, rate limits, and genuine token accounting remain unverified.
- **Dependencies & Priority:** Scoped API key & explicit authorization. **Priority: Medium**.

### OVR-10: Python 3.12 Benchmark & Test Reproducibility
- **Original Phase:** Phases H, L
- **Previous Status:** `Unverified`
- **New Status:** `Partially verified`
- **Verification Procedure:** Install Python 3.12 (`3.12.10` on Windows + `3.12.16` in `python:3.12-slim`), verify Ruff lint/format, FastAPI startup smoke, full `pytest` suite, live infrastructure tests, and benchmark reproducibility (`--all --report`).
- **Actual Result:** Phase L installed Windows Python `3.12.10` side-by-side (all dependencies installed; `ruff check .` passed; host Windows Application Control blocked unsigned `ormsgpack.cp312-win_amd64.pyd` inside `%TEMP%\orch-py312-verify`), AND verified the full runtime/test suite inside `python:3.12-slim` (`Python 3.12.16`, `fastapi 0.165.0`, `pydantic 2.14.4`, `psycopg 3.3.9`): `ruff check .` + `ruff format --check .` passed, `402 passed, 4 skipped` offline tests passed, and all `4 passed` live Postgres 16/Redis 7/multi-instance tests passed (exposing & fixing a Starlette `1.10.0` `BaseHTTPMiddleware` `request.state` bug). Host Windows benchmark runner under Python 3.12 (`--all --report`) remains blocked by host WDAC `.pyd` policy on `%TEMP%` (or runnable inside Linux container / signed wheel).
- **Evidence:** [phase-l-infrastructure-integration-report.md](phase-l-infrastructure-integration-report.md).
- **Remaining Limitation / Blocker:** Host Windows WDAC/App Control policy blocked unsigned `ormsgpack` `.pyd` inside `%TEMP%`; Python 3.12 benchmark baseline comparison not yet re-run.
- **Next Required Action:** Run `benchmarks.runners.benchmark_runner --all --report` inside `python:3.12-slim` container or CI `ubuntu-latest` Python `3.12`.
- **Dependencies & Priority:** Linux/CI runner or WDAC exception for host venv. **Priority: High**.

### OVR-11: ONNX Cold-Start vs Warm Inference Separation
- **Original Phase:** Phases C, H
- **Previous Status:** `Partially verified`
- **New Status:** `Partially verified`
- **Verification Procedure:** Run separate cold-load timing (`_get_ef()`) and warm inference (`N >= 20`) inside Python 3.12 Linux container and local host.
- **Actual Result:** Unchanged in Phase I; Phase H baseline still aggregates cold iteration 0 (`3609.59 ms` max) with iterations 1–4 (`p50=2221.44 ms`).
- **Evidence:** `benchmarks/scenarios/rag_retrieval.py#L196-L229` & `phase_h_baseline.json`.
- **Remaining Limitation:** Cold-start vs steady-state ONNX latency are conflated in one metric.
- **Dependencies & Priority:** Benchmark refinement + OVR-01/OVR-10. **Priority: Medium**.

### OVR-12: HTTP Client Pooling, RAG BM25 Scaling & Concurrency Bottlenecks
- **Original Phase:** Phases A (`AUD-016`), H
- **Previous Status:** `Not implemented`
- **New Status:** `Not implemented`
- **Verification Procedure:** Implement pooled HTTP client (preserving DNS pinning), cached/incremental BM25 index without embedding fetch, batch RAG ingestion, and async store offloading; verify via `--compare-baseline`.
- **Actual Result:** No application performance optimizations modified in Phase I.
- **Evidence:** Phase H baseline metrics (`phase_h_baseline.json`).
- **Remaining Limitation:** Single-worker ASGI throughput saturates at ~7–9 req/s with local Chroma memory; hybrid RAG scales linearly with corpus size.
- **Dependencies & Priority:** Post-verification optimization backlog. **Priority: Medium**.

### OVR-13: Remaining Documentation Drift Reconciliation (`AUD-012`)
- **Original Phase:** Phase A
- **Previous Status:** `Partially verified`
- **New Status:** `Verified` (for Phases A–J core docs; ongoing maintenance with future code changes)
- **Verification Procedure:** Reconcile system architecture, API reference, configuration reference, setup guide, Mermaid diagrams, and `README.md` against `src/app/` and run Markdown link + Mermaid syntax validation.
- **Actual Result:** Phase J reconciled `README.md`, `docs/development/{configuration,setup}.md`, `docs/api/{api-reference,overview}.md`, and `docs/architecture/{system-architecture,diagrams}.md` against actual `src/app/` routes, schemas, `Settings`, and Compose definitions; automated link and Mermaid syntax checks passed.
- **Evidence:** [phase-j-documentation-and-architecture-audit.md](phase-j-documentation-and-architecture-audit.md), [system-architecture.md](../architecture/system-architecture.md), and [api-reference.md](../api/api-reference.md).
- **Remaining Limitation:** Legacy overview narratives (`docs/architecture/{overview,component-map,runtime-flow}.md`) remain supplemental to authoritative `system-architecture.md` & `api-reference.md`.
- **Dependencies & Priority:** Completed in Phase J; keep updated alongside future PRs. **Priority: Low**.
