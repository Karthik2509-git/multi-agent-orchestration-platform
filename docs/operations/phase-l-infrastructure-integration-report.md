# Phase L — Live Infrastructure Enablement & Production Integration Report

**Date:** 2026-11-27
**Branch:** `feature/final-verification-deployment-readiness`
**Base Commit (`main`):** `d30aae1c615ab175c9b9b5011706eb9a362705f3`

---

## 1. Infrastructure & Environment Versions

| Component | Version / Image | Notes & Isolation Details |
|---|---|---|
| **Docker Desktop / Engine** | Docker `29.6.2`, Compose `v5.3.1`, WSL2 (`docker-desktop Running`) | Started on host; pre-existing user container `shellguard-redis` bound `:6379`, so `phase_l_verify` used ephemeral port overrides (`15432`/`16379`/`18000`) |
| **PostgreSQL** | `postgres:16-alpine` (`phase_l_postgres`) | `127.0.0.1:15432->5432`, named volume `phase_l_verify_postgres_data`, `pg_isready` healthy |
| **Redis** | `redis:7-alpine` (`phase_l_redis`) | `127.0.0.1:16379->6379`, `--requirepass` enabled, `--appendonly yes`, named volume `phase_l_verify_redis_data`, `redis-cli ping` healthy |
| **Backend Image** | `phase_l_verify-backend` (`python:3.12-slim`) | `Python 3.12.16`, non-root `10001:10001`, `/app`, pre-warmed ONNX cache, `.dockerignore` verified (`/app` contains only `data`, `src`) |
| **Container Python 3.12 Dependencies** | `fastapi 0.165.0`, `starlette 1.10.0`, `pydantic 2.14.4`, `psycopg 3.3.9` | Verified inside `phase_l_verify-backend` (`python:3.12-slim`) |
| **Host Python 3.12** | `Python 3.12.10` (`%TEMP%\orch-py312-verify`) | Installed side-by-side (`PrependPath=0`); `ruff 0.17.6`, `httpx 0.29.0`, `PyJWT 2.15.1`, `psycopg 3.3.9`, `langgraph 1.2.24`, `chromadb 1.5.9` installed |
| **Host Python (.venv)** | `Python 3.14.3` (`fastapi 0.141.1`, `starlette 1.6.0`) | Default repo venv preserved untouched |

---

## 2. Container Health & Persistence Verification (`phase_l_verify`)

- **Startup & `/api/v1/health`:**
  - `phase_l_postgres` (`postgres:16-alpine`): `Up (healthy)`
  - `phase_l_redis` (`redis:7-alpine`): `Up (healthy)`
  - `phase_l_backend` (`phase_l_verify-backend`): `10001:10001 | /app | healthy`
  - `GET http://127.0.0.1:18000/api/v1/health`: `200 OK` with `{"checkpointer": "connected", "vector_store": "ready", "memory_store": "ready", "redis": "non_critical"}`.
- **Named-Volume Persistence (`down` without `-v` + `up -d` + `restart`):**
  - Seeded RAG document (`201`), Postgres-checkpointed orchestration run (`200`), and Redis AOF key (`phase_l:persist_key`).
  - Executed `docker compose -p phase_l_verify ... down` (**no `-v`**) followed by `up -d --wait backend postgres redis`:
    - `GET /api/v1/knowledge/documents`: `200`, `phase_l_vol.txt` present (`True`)
    - `POST /api/v1/knowledge/search`: `200`, `1` search result returned
    - `SELECT count(*) FROM checkpoints WHERE thread_id='phase-l-thread-persist'`: `6`
    - `SELECT count(*) FROM resource_ownership WHERE resource_id='phase-l-thread-persist'`: `1`
    - `redis-cli GET phase_l:persist_key`: `"alive"`
  - Revoked token on `phase_l_backend` (`POST /api/v1/auth/revoke` -> `200`), ran `docker compose -p phase_l_verify ... restart backend redis`, and confirmed revoked token still returned **`401 Unauthorized`**.

---

## 3. PostgreSQL 16 Live Integration (`test_live_postgresql16_security_storage_lifecycle`)

Verified against live `postgres:16-alpine` (`phase_l_postgres`):
- Schema initialization & inspection via `pg_tables` and `pg_indexes`: confirmed `revoked_tokens`, `rate_limit_counters`, `idx_revoked_tokens_expires_at`, and `idx_rate_limit_counters_reset_at`.
- Revocation writes, reads, and wall-clock `1s` expiration (`1.3s` wait -> `is_revoked() == False`).
- `12`-way concurrent `asyncio.gather` `increment_window()` calls: returned exact monotonic counts `1..12`.
- Forced SQL transaction failure (`non_existent_table_for_rollback_test`) rolled back cleanly without poisoning pool connections.
- `cleanup_expired()` deleted manually expired `revoked_tokens` and `rate_limit_counters` rows (`>= 1` each).
- `close_checkpointer()` raised `SecurityStorageError("not initialized")` cleanly; subsequent `init_checkpointer()` reconnected and restored normal reads.

---

## 4. Redis 7 Live Integration (`test_live_redis7_security_storage_auth_lua_ttl_and_errors`)

Verified against live `redis:7-alpine` (`phase_l_redis` with `--requirepass`):
- Valid `AUTH` succeeded (`ping() == True`); invalid password, unreachable port, and `rediss://` mismatch on plaintext port raised `SecurityStorageError`.
- Exercised `AUTH`, `SELECT 1`, `PING`, `SET EX`, `EXISTS`, and `EVAL` Lua rate-limit script live.
- Verified `15`-way concurrent `increment_window()` calls: exact counts `1..15` with valid bounded TTLs.
- Created a raw Redis key without TTL (`TTL == -1`) and confirmed `increment_window()` automatically healed expiry (`1 <= TTL <= 10`).
- **Live Outage & Restart Recovery:** With two live Uvicorn instances (`RATE_LIMIT_FAIL_CLOSED=true` on `:18111`, `REVOCATION_FAIL_CLOSED=true` on `:18112`) using live Redis 7:
  - Pre-outage: `200 OK`
  - During `docker compose ... stop redis`: `:18111` returned **`503`** (limiter fail-closed) and `:18112` returned **`401`** (revocation fail-closed)
  - After `docker compose ... start redis`: both returned **`200 OK`** automatically without restarting Uvicorn or manually clearing records.

---

## 5. Multi-Instance HTTP Verification (`tests/test_phase_l_live_infra.py`)

Verified with **two independent OS Uvicorn worker subprocesses** per backend:
- **Live Redis 7 Multi-Instance:** Instance A & B passed `/api/v1/health` (`200`); revoking via `POST /api/v1/auth/revoke` on Instance A immediately returned `401` on Instance B; `1s` short revocation expired naturally (`200` on Instance B without manual cleanup); `10`-request concurrent burst across Instance A & B (`limit=6`) returned exact `6 x 200` and `4 x 429` (`Retry-After >= 1`).
- **Live PostgreSQL 16 Multi-Instance:** Instance A & B (`SelectorEventLoop` on Windows; native on Linux) cross-instance revoked via Instance A -> `401` on Instance B; `8`-request concurrent burst across Instance A & B (`limit=4`) returned exact `4 x 200` and `4 x 429`.

---

## 6. Failures Discovered & Remediated in Phase L

1. **Starlette `1.10.0` (`FastAPI 0.165.0`, Python 3.12) `BaseHTTPMiddleware` `request.state` Isolation Bug (Fixed):**
   - Running the Phase K.1 test suite inside `python:3.12-slim` exposed that Starlette `1.10.0` (`fastapi 0.165.0`) isolates `request.state` across `@app.middleware("http")`, breaking `ip_bucket_charged` propagation between `bind_correlation_context` (`src/app/main.py`) and `get_current_user` (`src/app/auth/dependencies.py`) and causing double-counting (`[401, 429, 429]`) on unauthenticated requests.
   - **Fix:** Added a mutable `ContextVar` container (`init_rate_limit_context`, `get_rate_limit_context`, `reset_rate_limit_context` in `src/app/security/rate_limit.py`) initialized in middleware and updated by `get_current_user`. Re-tested on both `Starlette 1.10.0` (`Python 3.12.16`) and `Starlette 1.6.0` (`Python 3.14.3`) — all passing.
2. **Windows `ProactorEventLoop` vs `psycopg` Async Pool (Identified & Documented):**
   - On Windows, `pytest-asyncio` and default `uvicorn` spawn `ProactorEventLoop`, which `psycopg_pool.AsyncConnectionPool` rejects (`Psycopg cannot use the 'ProactorEventLoop'`). Linux (`python:3.12-slim` container) uses `SelectorEventLoop` natively (`checkpointer="connected"` verified live), and Windows multi-instance / live Postgres integration tests explicitly specify `SelectorEventLoop`.
3. **Host Windows WDAC / Smart App Control Blocking `%TEMP%` `.pyd` (`Blocked` on Windows Host):**
   - Windows Application Control blocked loading newly downloaded unsigned `ormsgpack.cp312-win_amd64.pyd` inside `%TEMP%\orch-py312-verify`. Resolved Python 3.12 test execution cleanly inside the official `python:3.12-slim` container runtime (`Python 3.12.16`).
4. **Docker Port `:6379` Host Conflict (Handled cleanly via `-p phase_l_verify` override):**
   - Pre-existing user container `shellguard-redis` bound host `0.0.0.0:6379`; avoided interference via ephemeral Compose override ports (`15432`/`16379`/`18000`).

---

## 7. Verification Scope Matrix & Exact Results

| Scope Category | Command / Environment | Exact Result |
|---|---|---|
| **Python 3.12.16 (Linux `python:3.12-slim` container — Offline + Code Startup)** | `ruff check .` + `ruff format --check .` + `pytest tests/ -q` | `All checks passed!`, `216 files already formatted`, **`402 passed, 4 skipped in 53.76s`** (`PYTHONPATH=/tmp/repo:/tmp/devdeps`) |
| **Python 3.12.16 (Linux `python:3.12-slim` container — Live Postgres 16 & Redis 7)** | `PHASE_L_LIVE_INFRA=1 pytest tests/test_phase_l_live_infra.py -v` (`--network phase_l_verify_orchestrator_net`) | **`4 passed in 13.46s`** (actual `postgres:16-alpine` & `redis:7-alpine`) |
| **Python 3.14.3 (Host `.venv` — Live Postgres 16 & Redis 7)** | `PHASE_L_LIVE_INFRA=1 .venv\Scripts\pytest.exe tests/test_phase_l_live_infra.py -v` | **`4 passed in 21.10s`** (actual `postgres:16-alpine` & `redis:7-alpine`) |
| **Python 3.12.10 (Host Windows `%TEMP%` venv)** | `ruff check .` & dependency install | Installed cleanly (`ruff 0.17.6` passed); `pytest` blocked by Windows WDAC on unsigned `ormsgpack.cp312-win_amd64.pyd` |
| **Mock-based / Offline Suite Checks** | Mock LLM, in-memory/local RESP2 & pool doubles inside full `pytest tests/ -q` | Verified cleanly across both Python 3.14 (`host .venv`) and Python 3.12 (`python:3.12-slim`) |
| **Remaining Unverified / External Blockers** | External cloud OIDC IdP (`OVR-04`), AWS/cloud edge WAF (`OVR-06`), external OTLP collector (`OVR-07` unimplemented), live paid LLM API (`OVR-09`), host Python 3.12 benchmark re-run (`OVR-10`) | Tracked accurately in `docs/operations/outstanding-verification-register.md` |

---

## 8. Updated OVR Statuses

- **`OVR-01` (Docker Build & Runtime):** `Partially verified` → **`Verified`**
- **`OVR-02` (PostgreSQL Live Persistence & Ownership SQL):** `Partially verified` → **`Verified`**
- **`OVR-03` (Named-Volume Persistence & Recovery):** `Partially verified` → **`Verified`**
- **`OVR-05` (JWT Revocation Strategy):** `Partially verified` → **`Verified`**
- **`OVR-08` (Live Redis Connectivity & Shared Security Storage):** `Partially verified` → **`Verified`**
- **`OVR-06` (Rate Limiting & Ingress/WAF):** Remains **`Partially verified`** (app & live distributed Redis/Postgres verified; cloud WAF rules remain out-of-repo)
- **`OVR-10` (Python 3.12 Reproducibility):** `Unverified` → **`Partially verified`** (406/406 offline + live tests passed in `python:3.12-slim`; host Windows WDAC `.pyd` block + benchmark `--all --report` under Py3.12 pending)
