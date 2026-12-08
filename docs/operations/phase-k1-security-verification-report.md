# Phase K.1 — Adversarial Security Verification & Remediation Report

**Date:** 2026-11-27
**Branch:** `feature/final-verification-deployment-readiness`
**Base Commit (`main`):** `d30aae1c615ab175c9b9b5011706eb9a362705f3`

---

## 1. Executive Summary

An independent adversarial audit of the Phase K security hardening changes identified **11 concrete defects and verification gaps** across JWT revocation caching/inputs, PostgreSQL extended-query protocol SQL safety, Redis RESP2 reply parsing and Lua TTL healing, rate-limit bucket accounting (same-IP Admin multiplier cancellation and unauthenticated double-charging), trusted-proxy IPv4-mapped IPv6 handling, and production startup checks.

All remediable application defects were fixed and verified with **16 new adversarial unit, API, concurrency, multi-instance simulation, and failure-injection tests** (`tests/test_phase_k1_adversarial_security.py`), alongside the original **8 Phase K tests** (`tests/test_phase_k_security_hardening.py`). Live external Redis 7 (`127.0.0.1:6379`) and PostgreSQL 16 (`127.0.0.1:5432`) servers remained offline on the host during verification, so live multi-container backend checks remain tracked as `Partially verified`.

---

## 2. Adversarial Findings Discovered & Disposition

| ID | Severity | Component | Finding & Root Cause | Resolution / Status |
|---|---|---|---|---|
| **K1-01** | **High** | `src/app/security/storage.py` (`PostgresSecurityStore`) | `is_revoked()` executed a parameterized multi-statement string (`DELETE ...; SELECT ... WHERE token_key = %s`), which fails PostgreSQL / `psycopg` v3 extended query protocol (`cannot insert multiple commands into a prepared statement`). `_ensure_tables()` lacked an `asyncio.Lock`, lacked indexes on `expires_at` / `reset_at`, lacked query timeouts, lacked `ping()`, and never pruned expired `rate_limit_counters`. | **Fixed:** Split all SQL into single-statement executions, added loop-aware DDL lock, added `idx_revoked_tokens_expires_at` and `idx_rate_limit_counters_reset_at`, added `cleanup_expired()` + periodic bounded cleanup, native `make_interval(secs => %s)`, weakref pool tracking, `ping()`, and `asyncio.wait_for` bounds. Verified against strict single-statement async pool test double. |
| **K1-02** | **High** | `src/app/auth/dependencies.py` (`_get_token_validator`) | Validator cache key omitted `jwt_require_jti`, `revocation_enabled`, `revocation_fail_closed`, `revocation_default_ttl_seconds`, `security_storage_backend`, `security_redis_timeout_seconds`, and `auth_jwks_cache_ttl_seconds`, allowing a cached `OIDCJWTValidator` to enforce stale `Settings` policies. | **Fixed:** Added all revocation, `jti`, storage, and JWKS TTL fields to `_validator_cache` key (`test_validator_cache_does_not_leak_stale_jti_or_fail_closed_policy`). |
| **K1-03** | **High** | `src/app/main.py`, `src/app/auth/dependencies.py`, `src/app/security/rate_limit.py` | Pre-auth middleware charged `rl:<tier>:ip` against `base_limit` on all `/api/v1/*` requests, which (a) blocked single-IP `Admin` traffic at `base_limit` (nullifying `RATE_LIMIT_ADMIN_MULTIPLIER`), and (b) risked double-charging `ip` if auth errors also incremented `ip`. Additionally, fail-closed limiter outages returned `429` instead of `503`. | **Fixed:** Middleware charges `ip` (`base_limit`) for credential-less requests and `ip_shield` (`base_limit * max(1.0, admin_multiplier)`) for credentialed requests (`request.state.ip_bucket_charged`); `get_current_user` charges `ip` only on failed auth (`AuthenticationError` when not already charged) and `user` on valid callers (`X-RateLimit-*` attached on allowed + `429` responses; `503` + `Retry-After` on fail-closed storage outages). |
| **K1-04** | **High** | `src/app/security/storage.py` (`RedisSecurityStore`) | Malformed RESP replies (e.g. non-int `EVAL` array or `+OK` on `EXISTS`) triggered `int(...)` `ValueError` outside `_execute_pipeline`, bypassing `SecurityStorageError` fail-closed handling and leaking `500`. Lua `increment_window` could leave keys with `TTL=-1` without healing expiry; `wait_closed()` lacked timeout; `rediss://` lacked TLS context; `repr()` did not redact URL. | **Fixed:** Added strict CRLF/length framing checks, normalized post-pipeline reply coercion errors to `SecurityStorageError`, updated Lua to heal `TTL < 0`, bounded total exchange and `writer.wait_closed()` teardown timeouts, added `rediss://` SSL context, and safe `__repr__`. |
| **K1-05** | **Medium** | `src/app/api/v1/endpoints/auth.py`, `src/app/auth/revocation.py` | Blank/whitespace `jti` (`{"jti": "   "}`) bypassed `if payload.jti:` and triggered `ValueError` (`500`); explicit Admin revocations without `issuer` could miss issuer-stamped tokens; `revoke_token()` write errors did not emit `security_storage_errors(operation="revocation_write")`. | **Fixed:** Added Pydantic validator rejecting blank `jti` (`422`), defaulted omitted explicit `issuer` to configured active issuer, caught `(AuthenticationError, jwt.PyJWTError)` (`400`), and emitted `revocation_write` metric on storage failure (`503`). |
| **K1-06** | **Medium** | `src/app/security/rate_limit.py` | `_classify_endpoint_tier` mapped read-only `GET /api/v1/knowledge/documents` into `upload` tier; `extract_client_ip` did not unwrap IPv4-mapped IPv6 addresses (`::ffff:10.0.1.5`) or abort on malformed `X-Forwarded-For` hops. | **Fixed:** Restricted `upload` tier to mutating methods (`POST`/`PUT`/`PATCH`) on `/api/v1/knowledge/documents*`; normalized `ipv4_mapped` addresses and failed safe to `peer_ip` on corrupted XFF hops. |
| **K1-07** | **Medium** | `src/app/core/config.py` (`validate_production_startup`) | Production boot checks did not reject `SECURITY_STORAGE_BACKEND=redis` with empty `REDIS_URL`, or `SECURITY_STORAGE_BACKEND=postgres` with `CHECKPOINT_BACKEND != postgres`. | **Fixed:** Added explicit startup validation checks in `Settings.validate_production_startup()`. |
| **K1-08** | **Low (Accepted Residual)** | `src/app/observability/telemetry.py` | Repeated `TestClient`/lifespan cycles in one process log OpenTelemetry SDK `Overriding of current MeterProvider is not allowed` warning safely without losing counters. | Accepted behavior; tracked separately in CI telemetry notes. |
| **K1-09** | **High (Infra)** | External Redis 7 (`OVR-08`) | `127.0.0.1:6379` closed; live Redis 7 container not running locally. | **Remaining (`OVR-08` `Partially verified`)**; protocol/Lua client verified via local `asyncio` RESP2 doubles only. |
| **K1-10** | **High (Infra)** | External PostgreSQL 16 (`OVR-02`) | `127.0.0.1:5432` closed; live PostgreSQL 16 container not running locally. | **Remaining (`OVR-02` `Partially verified`)**; SQL schema/queries verified via strict local async pool double only. |
| **K1-11** | **High (Infra)** | Edge Ingress WAF (`OVR-06`) & External IdP (`OVR-04`) | Application rate limiting does not replace cloud edge ALB/WAF throttling; real external OIDC IdP & BFF cookie flow not reachable locally. | **Remaining (`OVR-04`, `OVR-06` `Partially verified`)**. |

---

## 3. Verification Scope Clarification

All tests in `tests/test_phase_k1_adversarial_security.py` and `tests/test_phase_k_security_hardening.py` fall into explicitly distinct categories:

1. **Unit & Contract Tests:** Input/policy validation, `_get_token_validator` cache isolation, XFF/IPv6-mapped extraction, production boot checks, strict single-statement PostgreSQL SQL + DDL/cleanup contract double, and parameterized malformed RESP2 frame normalization.
2. **Concurrency & Multi-Instance Simulations:** Shared local `asyncio` stateful RESP2 TCP test server mediating concurrent requests across two `RateLimiterService` / `TokenRevocationService` instances.
3. **API & Failure-Injection Tests:** FastAPI `TestClient` / `httpx.ASGITransport` requests covering OIDC RS256 JWKS Bearer + Cookie revocation, unauthenticated/forged/Operator/Admin rate-limit tiers, Redis socket timeouts, revocation-write `503`, and fail-closed rate-limit `503`.
4. **Live Redis 7 / PostgreSQL 16 Integration Tests:** **Not executed** in this offline environment (`127.0.0.1:5432` and `127.0.0.1:6379` closed).

---

## 4. Updated OVR Statuses

- **`OVR-05` (JWT Revocation Strategy):** Remains `Partially verified` (application logic, OIDC RS256, replay, cache key isolation, and failure injection verified; live Redis 7 / Postgres 16 pending).
- **`OVR-06` (Rate Limiting and Ingress/WAF):** Remains `Partially verified` (non-overlapping `ip` / `ip_shield` / `user` buckets, Admin multiplier, `429`/`503` headers, and local multi-instance RESP2 concurrency verified; live Redis 7 and edge WAF pending).
- **`OVR-08` (Live Redis Connectivity & Shared Security Storage):** Remains `Partially verified` (hardened RESP2 parser, Lua TTL healing, TLS support, and failure/timeout injection verified via local test doubles; live Redis 7 container offline).
