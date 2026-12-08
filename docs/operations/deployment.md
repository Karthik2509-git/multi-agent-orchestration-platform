# Deployment & Infrastructure Operations

This document describes the container architecture, infrastructure composition, and deployment verification procedures.

---

## 1. Container Architecture

The production environment packages both backend and frontend as non-root multi-stage containers:

### Backend (`Dockerfile`)
- **Base Image**: `python:3.12-slim` (builder + runtime stages; no build tools in runtime).
- **Security Posture**: Executes under an unprivileged non-root user (`appuser` with deterministic UID/GID `10001`).
- **Offline Embedding Cache**: Pre-warms Chroma's `all-MiniLM-L6-v2` ONNX model into `/home/appuser/.cache` during image build (`PRELOAD_ONNX_MODEL=true`) for reproducible offline startup.
- **File System Permissions**: Pre-provisions `/app/data/chroma` and `/app/data/chroma_memory` with ownership `10001:10001`.
- **Port & Signals**: Listens on TCP port `8000`, uses `STOPSIGNAL SIGTERM` and Uvicorn `--timeout-graceful-shutdown 30`.
- **Healthcheck**: Evaluates `curl -f http://localhost:8000/health || exit 1`.

### Frontend (`frontend/Dockerfile`)
- **Base Image**: `node:24-slim` (`deps`, `builder`, and `runner` stages; runtime excludes `devDependencies`, tests, source tree, and `.env*`).
- **Build**: Installs with `pnpm install --frozen-lockfile` (`frontend/pnpm-lock.yaml`) and runs Next.js production build with `output: "standalone"` (`frontend/next.config.ts`).
- **Security Posture**: Executes `node server.js` as non-root `nextjs` (`UID/GID 10001`), never receives LLM API keys or `NEXT_PUBLIC_*` secrets.
- **Port, Signals & Healthcheck**: Listens on `3000`, sets `STOPSIGNAL SIGTERM`, and verifies `/api/auth/session` on `127.0.0.1:3000` using Node `fetch`.

---

## 2. Infrastructure Services & Full-Stack Compose (`docker-compose.yml` & `docker-compose.prod.yml`)

The platform defines four coordinated services (`frontend`, `backend`, `postgres`, `redis`) on `orchestrator_net`:
- **Development (`docker-compose.yml`)**: Binds `frontend` (`3000`), `backend` (`8000`), `postgres` (`5432`), and `redis` (`6379`) strictly to `127.0.0.1`, sets resource limits (`mem_limit`, `cpus`), `no-new-privileges:true`, `init: true`, and mounts persistent named volumes (`postgres_data`, `redis_data`, `chroma_data:/app/data`). `frontend` connects to `backend` internally via `FASTAPI_INTERNAL_URL=http://backend:8000` (`depends_on: backend: condition: service_healthy`).
- **Production Overlay (`docker-compose.prod.yml`)**: Run via `docker compose -f docker-compose.yml -f docker-compose.prod.yml up -d --build` to enforce `APP_ENV=production`, `DEBUG=false`, `TELEMETRY_RECORD_PAYLOADS=false`, `AUTH_DEV_BYPASS_ENABLED=false`, `ALLOW_DEV_TOKEN_BINDING=false`, `restart: always`, and remove host port bindings (`ports: !reset []`) from `backend`, `postgres`, and `redis` while exposing `frontend` on `3000:3000`.
- **Production Auth, Secrets & CORS Startup Gates**: In `APP_ENV=production`, `Settings` and `lifespan()` reject `AUTH_MODE=dev`, `AUTH_DEV_BYPASS_ENABLED=true`, `CORS_ORIGINS="*"`, weak `POSTGRES_PASSWORD`/`DATABASE_URL` defaults, `<32`-character `JWT_SECRET_KEY`, and missing JWT (`JWT_SECRET_KEY` / `JWT_PUBLIC_KEY`) or OIDC (`OIDC_ISSUER` + `OIDC_AUDIENCE`) configuration. `docker-compose.prod.yml` also requires explicit non-empty `POSTGRES_PASSWORD`, `CORS_ORIGINS`, and `STUDIO_ALLOWED_ORIGINS` at interpolation time and never defaults `LLM_PROVIDER` or `RAG_EMBEDDING_PROVIDER` to `mock`.
- **Environment Variable Forwarding**: `docker-compose.yml` forwards `LLM_PROVIDER`, OpenRouter/Gemini/Groq/OpenAI keys & models, `RAG_EMBEDDING_PROVIDER`, Chroma volume paths (`/app/data/chroma`, `/app/data/chroma_memory`), PostgreSQL, Redis, auth/JWT/OIDC, rate-limit, and telemetry settings via Compose `${VAR:-default}` interpolation so runtime secrets remain injected at container start without baking `.env` into images.
- **Persistent Volumes**: `chroma_data` (`/app/data`), `postgres_data` (`/var/lib/postgresql/data`), and `redis_data` (`/data`) persist across `docker compose down` / `up -d` cycles (never pass `-v` unless intentionally wiping volumes).

### Windows PowerShell Operations

```powershell
# Prerequisites: Docker Desktop running; copy .env.example to .env and configure OpenRouter
Copy-Item .env.example .env

# Start full local stack (frontend http://127.0.0.1:3000, backend health http://127.0.0.1:8000/api/v1/health)
docker compose up -d --build

# Check service status and inspect logs
docker compose ps
docker compose logs -f frontend backend

# Restart services or stop cleanly without deleting volumes
docker compose restart frontend backend
docker compose down
```

- **External Cloud Prerequisites (Not Automated Here)**: Azure Container Apps / AKS deployment, managed PostgreSQL/Redis TLS endpoints, Azure Key Vault secret injection, HTTPS ingress/WAF, external OIDC IdP, and OTLP collector export remain external deployment responsibilities.
- **Telemetry & Correlation Configuration**: Configure `TELEMETRY_ENABLED`, `TELEMETRY_EXPORTER` (`memory | console | none`), `TELEMETRY_SERVICE_NAME`, `TELEMETRY_MAX_IN_MEMORY_SPANS`, and `LOG_LEVEL`. `TELEMETRY_RECORD_PAYLOADS` is forced to `false` in production, and HTTP responses return `X-Execution-ID` / `X-Trace-ID` correlation headers.
- **DSN Safety**: `backend` passes `POSTGRES_SERVER`, `POSTGRES_PORT`, `POSTGRES_DB`, `POSTGRES_USER`, and `POSTGRES_PASSWORD`, allowing `Settings` (`src/app/core/config.py`) to percent-encode special characters safely when assembling `database_url`.
- **Redis Role**: Redis 7 (`redis:7-alpine`) backs distributed JWT revocation and tiered API rate limiting (`RedisSecurityStore`) when `SECURITY_STORAGE_BACKEND=auto` (in production) or `redis`. `/api/v1/health` still reports `"redis": "non_critical"`, while `REVOCATION_FAIL_CLOSED` and `RATE_LIMIT_FAIL_CLOSED` govern outage handling.

---

## 3. Deployment Verification Script (`scripts/verify_deployment.py`)

The repository includes a standalone deployment smoke script (`scripts/verify_deployment.py`) to validate a live deployment.

### Usage
```bash
# Validate against local instance
python scripts/verify_deployment.py --base-url http://127.0.0.1:8000

# Validate with custom timeout
python scripts/verify_deployment.py --base-url http://127.0.0.1:8000 --timeout 60
```

### Verification Pipeline
The script executes 5 strict sequential validation gates:

1. **Step A — Liveness**: Calls `GET /health` and validates `{"status": "ok"}` with status code `200`.
2. **Step B — Readiness**: Calls `GET /api/v1/health` and verifies that database and vector store subsystems report ready.
3. **Step C — RAG Document Ingestion & Query**:
   - Ingests a synthetic document into `/api/v1/knowledge/documents`.
   - Executes `/api/v1/knowledge/query` and confirms retrieved citations.
4. **Step D — Semantic Memory Storage & Search**:
   - Stores a memory record via `/api/v1/memory`.
   - Searches via `/api/v1/memory/search` and verifies ranking retrieval.
5. **Step E — Multi-Agent Orchestration**:
   - Submits a task to `/api/v1/orchestration/run`.
   - Requires status code `200`, `status ∈ {"completed", "interrupted"}`, valid matching `thread_id`, and a populated answer string. Exits with code `1` on any failure.

---

## 4. Current Verification Status & Honest Boundaries

To maintain engineering integrity, the platform distinguishes between what has been tested versus what remains bounded by environment constraints:

| Verification Area | Method | Status |
|---|---|---|
| **FastAPI REST API Surface** | Automated Pytest / TestClient | ✅ Verified (baseline + regression tests) |
| **LangGraph Multi-Agent Flow** | In-process & Mock Provider Tests | ✅ Verified |
| **PostgreSQL Pool, DSN & Live Integration** | Live `postgres:16-alpine` (`phase_l_verify`), SQL tables/indexes, concurrency, recovery | ✅ Verified (Phase L live integration & multi-instance HTTP) |
| **Redis Auth, Lua Rate Limits & Outage Recovery** | Live `redis:7-alpine` (`--requirepass`, `phase_l_verify`), RESP2 & two-process HTTP | ✅ Verified (Phase L live integration & container stop/start recovery) |
| **Chroma Vector & Memory Restart Persistence** | Local disk + live Docker named volume (`phase_l_verify_chroma_data`) | ✅ Verified |
| **Docker & Compose Config Syntax** | `docker compose config --quiet` (dev + prod overlay) & static tests | ✅ Verified |
| **Live Container Build & Startup on Host** | Docker Engine `29.6.2`, `python:3.12-slim` image, non-root `10001:10001` | ✅ Verified (Phase L isolated `phase_l_verify` project) |
| **Live Container Restart Persistence** | `docker compose down` (no `-v`) + `up -d` + `restart backend redis` | ✅ Verified (Phase L across `postgres_data`, `redis_data`, `chroma_data`) |
| **Service-Backed & Multi-Instance Workflows** | `PHASE_L_LIVE_INFRA=1` & `pytest -m "service_backed or e2e"` | ✅ Verified (Redis 7 & PostgreSQL 16 live multi-instance HTTP) |
