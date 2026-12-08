![Multi-Agent Orchestration Platform](docs/assets/multi-agent-platform-banner.png)

# Multi-Agent Orchestration Platform

**An interactive full-stack AI platform where a LangGraph supervisor coordinates specialized agents, guarded tools, Hybrid RAG, human approval gates, and durable PostgreSQL checkpoints.**

[![Python 3.12+](https://img.shields.io/badge/Python-3.12%2B-3776AB?style=flat-square&logo=python&logoColor=white)](pyproject.toml)
[![FastAPI](https://img.shields.io/badge/FastAPI-Backend-009688?style=flat-square&logo=fastapi&logoColor=white)](src/app/main.py)
[![LangGraph](https://img.shields.io/badge/LangGraph-StateGraph-6366F1?style=flat-square)](src/app/orchestration/graph.py)
[![Next.js 16](https://img.shields.io/badge/Next.js-16%20Studio%20%2B%20BFF-0F172A?style=flat-square&logo=nextdotjs&logoColor=white)](frontend/package.json)
[![Tests](https://img.shields.io/badge/Tests-402%20Backend%20%7C%2028%20Frontend-10B981?style=flat-square)](#testing-and-benchmarks)

[Product Walkthrough](#product-walkthrough) · [How it works](#how-it-works) · [Capabilities](#real-capabilities) · [Run it locally](#run-it-locally) · [Engineering Details](#engineering-details)

---

### What problem does this solve?

Single-prompt LLM scripts break quickly on multi-step work: math gets guessed instead of computed, web lookups lack SSRF protection, state vanishes on restarts, and sensitive actions run with no human checkpoint.

### Why multiple agents?

Splitting reasoning into a **Supervisor** and focused **Research, Data, Code, and Final** agents keeps each step bounded, tool-verified, inspectable, and resumable—all surfaced through a Next.js control plane whose same-origin BFF keeps API keys strictly on the server.

---

## Table of Contents

- [Product Walkthrough](#product-walkthrough)
- [How it works](#how-it-works)
- [Real Capabilities](#real-capabilities)
- [Run it locally](#run-it-locally)
- [Engineering Details](#engineering-details)
- [Limitations & Cloud Prerequisites](#limitations--cloud-prerequisites)
- [Project Information](#project-information)

---

## Product Walkthrough

Every screenshot below was captured at `1440×900` directly from the live containerized Next.js Studio and FastAPI stack (`http://127.0.0.1:3001`).

### 1. Command Workspace (`/workspace`)

![Command Workspace showing Task Composer, HITL Thread Gate, and LangGraph Topology](docs/assets/screenshots/workspace.png)

Submit multi-agent workflows or single-agent tool runs, attach existing `thread_id` checkpoints, toggle human approval gates, and inspect the reconstructed LangGraph path. **Why it matters:** turns opaque agent loops into a structured workspace with clear inputs, cycle visibility, and instant status feedback.

### 2. Knowledge & Hybrid RAG (`/knowledge`)

![Knowledge and Memory Workspace showing live ChromaDB corpus and Hybrid RRF search](docs/assets/screenshots/knowledge.png)

Ingest `.txt`, `.md`, `.pdf`, `.json`, or `.csv` files into ChromaDB, compare `rrf`, `weighted`, `semantic`, and `bm25` retrieval, run cited Q&A, and inspect scoped semantic memories. **Why it matters:** grounds agent answers in verifiable document chunks with live relevance scores instead of relying on model memory alone.

### 3. Human-in-the-Loop Governance & Replay (`/approvals`)

![HITL Governance and Execution Replay Workspace](docs/assets/screenshots/approvals.png)

Inspect paused threads by `thread_id`, approve/reject/modify/take over interrupted workflows, or fork historical checkpoints with Admin-only route, model, or mock-tool overrides. **Why it matters:** ensures high-consequence or low-confidence steps pause cleanly for human sign-off and bugs remain reproducible.

### 4. Capabilities & Guardrails (`/capabilities`)

![Capabilities Workspace showing active OpenRouter provider, MCP status, and security controls](docs/assets/screenshots/capabilities.png)

Inspect active LLM provider readiness (`openrouter/free` active without exposing keys), MCP server state, native guarded tools, and server-side RBAC/SSRF rules. **Why it matters:** operators immediately see which providers and tools are active without opening `.env` files or exposing secrets in the browser.

### 5. Runtime Telemetry (`/telemetry`)

![Runtime Telemetry Workspace showing captured HTTP calls and correlation headers](docs/assets/screenshots/telemetry.png)

Track real-time client request latency (`RTT`), HTTP outcomes, rate-limit quotas, and propagated `X-Execution-ID` / `X-Trace-ID` headers returned by FastAPI. **Why it matters:** links every UI interaction to backend trace IDs for rapid debugging without leaking request credentials.

> [!NOTE]
> **Completed execution screenshot status:** A dedicated live completed multi-agent execution capture (`agent-execution.png`) is not included here because the running container's OpenRouter credential returned `AuthenticationError` upstream during capture. Rather than substituting mock responses or editing screenshots, only verified live captures are shown.

---

## How it works

```text
User request  →  Supervisor  →  Specialized agents  →  Tools & knowledge  →  Final response
```

```mermaid
flowchart LR
    User["User Request<br/>(Next.js BFF)"] --> Mem["Memory Pre-Check<br/>(ChromaDB)"]
    Mem --> Sup["Supervisor Agent<br/>(Routing + Step Guard)"]
    Sup -->|research| Res["Research Agent"]
    Sup -->|data| Data["Data Agent"]
    Sup -->|code| Code["Code Agent"]
    Res & Data & Code --> Tools["Guarded Tools & Hybrid RAG<br/>(Calculator · SafeHTTP · MCP)"]
    Tools --> Sup
    Sup -->|final or review| Gate{"Approval Gate<br/>(HITL interrupt)"}
    Gate -->|approved| Final["Final Agent<br/>(Synthesized Response)"]
```

| Stage / Agent | Responsibility in the Workflow |
|---|---|
| **Supervisor** | Reads task + prior specialist outputs and routes to the next agent within a hard ceiling (`MAX_ORCHESTRATION_STEPS = 8`). |
| **Research Agent** | Gathers information via `KnowledgeSearchTool` (Hybrid RAG) and allowlisted URLs via SSRF-hardened `SafeHTTPGetTool`. |
| **Data Agent** | Executes deterministic calculations through the AST-based `CalculatorTool` (`no eval()`) and structured tool calls. |
| **Code Agent** | Produces code structure and technical explanations using the tool registry without ever executing shell commands. |
| **Approval Gate & Final Agent** | Pauses at `interrupt()` when human review is requested or confidence drops below `0.65`, then synthesizes the verified final response and persists long-term strategy memories. |

---

## Real Capabilities

| Capability | What is Actually Implemented | Key Boundary / Honest Scope |
|---|---|---|
| **Multi-Agent Orchestration** | LangGraph `StateGraph` supervisor + 4 specialists, plus single-agent `ToolCallingAgent` loop (`/api/v1/agent/run`) | Specialist nodes run one LLM pass per hop; `ToolCallingAgent` runs up to `5` iterations |
| **Guarded Tool Calling** | `ToolRegistry` with 10-call budget, 3-failure disablement, 64 KB/1 MB caps, AST math, DNS-pinned HTTP allowlist | No arbitrary shell/Python execution tool (`CodeAgent` is strictly non-executing) |
| **MCP Integration** | FastMCP client/server (`mcp.local.calculator`, `mcp.local.text_stats`) via `MCPToolAdapter` | Disabled by default (`MCP_ENABLED=false`) until explicitly enabled |
| **Hybrid RAG & Knowledge** | Streaming `.txt`/`.md`/`.pdf`/`.json`/`.csv` upload, ONNX `all-MiniLM-L6-v2` + BM25 + RRF ($\alpha=0.6$), cited Q&A | External `openai` embeddings require `OPENAI_API_KEY`; `mock` is 64d test-only |
| **HITL Approvals** | Policy escalation (`require_human_review` or confidence `< 0.65`) + `GET /hitl/pending/{id}` + `POST /hitl/resume/{id}` | Threads are inspected by exact `thread_id` (no global pending queue endpoint) |
| **Persistence & Replay** | `AsyncPostgresSaver` + `ChromaVectorStore` + `ChromaMemoryStore` + Admin `POST /orchestration/replay` forking | Replays with live external LLMs remain nondeterministic unless tool overrides are supplied |
| **Security & Auth** | Same-origin BFF (`validateSameOrigin`), HTTPOnly cookies, JWT/OIDC verification, RBAC, SHA-256 `jti` revocation, Redis/Postgres rate limits | Dev bypass is blocked in `APP_ENV=production`; external IdP provisioning is required for cloud deploy |
| **Observability** | OpenTelemetry spans, bounded metrics, `X-Execution-ID` / `X-Trace-ID`, log secret redaction, `MODEL_PRICING_REGISTRY` | In-process exporters (`memory \| console \| none`); external OTLP collector not wired by default |

---

## Run it locally

### 1. Clone the repository

```powershell
git clone https://github.com/Karthik2509-git/multi-agent-orchestration-platform.git
cd multi-agent-orchestration-platform
```

### 2. Configure environment variables

Copy [.env.example](.env.example) to `.env` (gitignored — **never commit real API keys**):

```powershell
Copy-Item .env.example .env
```

Edit `.env` with a valid free-tier or commercial key (for example `openrouter` using `OPENROUTER_API_KEY`, `gemini` using `GEMINI_API_KEY`, or `groq` using `GROQ_API_KEY`) and local Docker Studio defaults:

```ini
LLM_PROVIDER="openrouter"
OPENROUTER_API_KEY="<your-openrouter-api-key>"
OPENROUTER_MODEL="openrouter/free"

# Local container development access (prohibited when APP_ENV="production")
AUTH_MODE="dev"
AUTH_DEV_BYPASS_ENABLED=true
NEXT_PUBLIC_STUDIO_AUTH_HINT="dev"
STUDIO_ALLOWED_ORIGINS="http://localhost:3001,http://127.0.0.1:3001"
```

### 3. Start the application using Docker Compose

```powershell
docker compose up -d --build
```

All four services start together: `frontend` (`3001->3000`), `backend` (`8000->8000`), `postgres` (`5432->5432`), and `redis` (`6380->6379`, internal `6379`).

### 4. Open the frontend

- **Frontend Studio UI:** [http://127.0.0.1:3001](http://127.0.0.1:3001)
- **Backend Readiness & Health:** [http://127.0.0.1:8000/api/v1/health](http://127.0.0.1:8000/api/v1/health)
- **Backend OpenAPI Explorer *(non-prod)*:** [http://127.0.0.1:8000/docs](http://127.0.0.1:8000/docs)

### 5. Explore the application

1. Submit a task in **`/workspace`** (or toggle `require_human_review` to pause at HITL).
2. Upload a `.txt` or `.md` file in **`/knowledge`** and run Hybrid RRF search or RAG Q&A.
3. Inspect paused runs or fork checkpoints in **`/approvals`**, check active provider config in **`/capabilities`**, and trace RTT + `X-Trace-ID` headers in **`/telemetry`**.

```powershell
# Inspect container logs or stop cleanly while preserving Postgres, Redis, and Chroma volumes
docker compose logs -f frontend backend
docker compose down
```

<details>
<summary><strong>Alternative: Run natively without Docker (PowerShell mock or real provider) &amp; Production Compose</strong></summary>

#### Run natively without Docker (Offline Mock Mode)

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt

# Terminal 1 — FastAPI (http://127.0.0.1:8000)
$env:LLM_PROVIDER="mock"; $env:RAG_EMBEDDING_PROVIDER="mock"; $env:CHECKPOINT_BACKEND="memory"
$env:AUTH_MODE="dev"; $env:AUTH_DEV_BYPASS_ENABLED="true"; $env:REDIS_URL=""
.\.venv\Scripts\python.exe -m uvicorn --app-dir src app.main:app --host 127.0.0.1 --port 8000

# Terminal 2 — Next.js Studio (http://127.0.0.1:3000)
Set-Location frontend
pnpm install --frozen-lockfile
$env:FASTAPI_INTERNAL_URL="http://127.0.0.1:8000"; $env:NEXT_PUBLIC_STUDIO_AUTH_HINT="dev"
pnpm dev
```

#### Production Compose (`docker-compose.prod.yml`)

Running `docker compose -f docker-compose.yml -f docker-compose.prod.yml up -d --build` removes host ports from `backend`, `postgres`, and `redis`, enforces `APP_ENV=production`, disables dev bypass and token binding, and requires non-empty `POSTGRES_PASSWORD`, `CORS_ORIGINS`, `STUDIO_ALLOWED_ORIGINS`, real LLM credentials, and `JWT_SECRET_KEY` (≥ 32 chars) / `JWT_PUBLIC_KEY` or `OIDC_*`.

</details>

---

## Engineering Details

All deep architectural specifications, testing results, benchmark methodology, and design records are organized below to keep the main walkthrough clean.

<details>
<summary><strong>1. Architecture &amp; Technology Stack</strong></summary>

| Layer | Technologies & Components | Location |
|---|---|---|
| **Frontend & BFF** | Next.js 16 (`App Router`, `output: "standalone"`), React 19, TypeScript 5.9, Tailwind CSS 4, `@xyflow/react`, Zustand, TanStack Query, Zod | [frontend/](frontend/) |
| **API & Security** | FastAPI, Uvicorn, Pydantic Settings, PyJWT, RBAC, SHA-256 revocation, Redis/Postgres rate limiter | [src/app/api/](src/app/api/), [src/app/auth/](src/app/auth/), [src/app/security/](src/app/security/) |
| **Orchestration & LLM** | LangGraph `StateGraph`, `AsyncOpenAI` (`openrouter`, `groq`, `openai`), `google-genai` (`gemini`), `MockLLMProvider` | [src/app/orchestration/](src/app/orchestration/), [src/app/llm/](src/app/llm/) |
| **Tools & MCP** | `ToolRegistry`, `CalculatorTool` (AST), `SafeHTTPGetTool` (SSRF), `KnowledgeSearchTool`, `mcp` SDK v2 | [src/app/tools/](src/app/tools/), [src/app/mcp/](src/app/mcp/) |
| **RAG, Memory & DB** | ChromaDB (`knowledge_base`, `agent_memory`), ONNX `all-MiniLM-L6-v2`, `pypdf`, PostgreSQL 16 (`psycopg`), Redis 7 | [src/app/rag/](src/app/rag/), [src/app/memory/](src/app/memory/) |
| **Containers & CI** | Non-root multi-stage [Dockerfile](Dockerfile) (`python:3.12-slim`) & [frontend/Dockerfile](frontend/Dockerfile) (`node:24-slim`), Compose v2 | [docker-compose.yml](docker-compose.yml), [docker-compose.prod.yml](docker-compose.prod.yml) |

</details>

<details>
<summary><strong>2. Agent, Guardrail &amp; MCP Internals</strong></summary>

- **LangGraph Topology ([src/app/orchestration/graph.py](src/app/orchestration/graph.py)):** `START` → `memory_retrieval` → `supervisor` ↔ conditional specialist nodes (`research`, `data`, `code`) → `approval_gate` → `final` → `END`.
- **Single-Agent Mode ([src/app/agents/tool_calling_agent.py](src/app/agents/tool_calling_agent.py)):** Multi-iteration LLM + tool loop (`AGENT_MAX_ITERATIONS = 5`) exposed via `POST /api/v1/agent/run`.
- **Guardrails ([src/app/tools/guardrails.py](src/app/tools/guardrails.py), [src/app/tools/execution_context.py](src/app/tools/execution_context.py)):** Enforces `MAX_TOOL_CALLS_PER_RUN=10`, consecutive-failure tool disablement (`3`), `64 KB` JSON input / `1 MB` output bounds, and `tool:sensitive` RBAC permission checks on `http_get`.
- **MCP Adapter ([src/app/mcp/](src/app/mcp/)):** Converts external/local FastMCP tool definitions into `BaseTool` instances prefixed with `mcp.<server>.<name>`, governed by `MCP_ALLOWED_TOOLS` and `mcp:execute` permission.

</details>

<details>
<summary><strong>3. RAG Pipeline, Dual-Tier Memory &amp; Persistence</strong></summary>

- **Hybrid RAG ([src/app/rag/](src/app/rag/)):** Bounded upload streaming (`10 MB` cap), `RecursiveChunker` (`800` chars, `150` overlap default), dense embeddings (`local` 384d ONNX `all-MiniLM-L6-v2`, `mock` 64d test vectors, or `openai` 1536d), BM25 lexical scoring, and Reciprocal Rank Fusion ($\alpha = 0.6$, $k = 60$). Note: `RAG_EMBEDDING_PROVIDER` is independent of `LLM_PROVIDER`.
- **Working Memory ([src/app/memory/working_memory.py](src/app/memory/working_memory.py)):** `AsyncPostgresSaver` (`CHECKPOINT_BACKEND=postgres`) with self-healing `asyncio.Lock` pool recovery on `/api/v1/health`, or `MemorySaver` locally.
- **Semantic Memory ([src/app/memory/](src/app/memory/)):** Stored in Chroma collection `agent_memory` with `scope_id`/owner/tenant filtering, composite ranking ($0.65\text{ sim} + 0.25\text{ imp} + 0.10\text{ recency}$), cosine deduplication (`0.90`), and optional TTL sweeps.

</details>

<details>
<summary><strong>4. Security, Authentication &amp; Production Gates</strong></summary>

- **Browser Boundary ([frontend/src/lib/server/bff.ts](frontend/src/lib/server/bff.ts)):** Mutating routes (`POST`, `PUT`, `PATCH`, `DELETE`) enforce `validateSameOrigin` (`Origin` / `Referer` against `STUDIO_ALLOWED_ORIGINS` and `Sec-Fetch-Site`), ignore spoofable `X-Forwarded-*` headers, forward `orch_access_token` as an HTTPOnly cookie, and block `ALLOW_DEV_TOKEN_BINDING` whenever `NODE_ENV=production`.
- **API Boundary ([src/app/auth/](src/app/auth/), [src/app/security/](src/app/security/), [src/app/core/config.py](src/app/core/config.py)):** Supports `jwt` (`HS256+`, `RS256`, `ES256`, `EdDSA`), `oidc` (JWKS discovery caching), and non-prod `dev`. `APP_ENV=production` rejects `AUTH_MODE=dev`, `CORS_ORIGINS="*"`, weak `POSTGRES_PASSWORD`, `<32`-char `JWT_SECRET_KEY`, and process-local `memory` security storage.

</details>

<details id="testing-and-benchmarks">
<summary><strong>5. Testing &amp; Verification + Offline Benchmarks</strong></summary>

#### Latest Verified Test Results

| Suite | Command | Result |
|---|---|---|
| **Backend Pytest (Offline)** | `$env:LLM_PROVIDER="mock"; $env:RAG_EMBEDDING_PROVIDER="mock"; $env:CHECKPOINT_BACKEND="memory"; pytest tests\ -ra --tb=short` | **402 passed, 0 failed, 4 skipped** (`406` total, `98.93s`) |
| **Docker Config Tests** | `pytest tests\test_docker_config.py -v` | **4 passed** (`0.14s`) |
| **Python Lint & Format** | `ruff check src tests` & `ruff format --check src tests` | **Passed** (`exit 0`, `187` files formatted) |
| **Frontend Checks** | `pnpm typecheck`, `pnpm lint`, `pnpm test` (`vitest run`) | **Passed** (`9` files, `28` tests in `18.14s`) |
| **Frontend Build** | `pnpm build` (`next build`, `output: "standalone"`) | **Passed** (`11/11` routes, standalone server emitted) |
| **Compose Config** | `docker compose config --quiet` (dev & prod overlay) | **Passed** (`exit 0` dev; `exit 0` prod with secrets) |
| **Live Infra *(Opt-in)*** | `PHASE_L_LIVE_INFRA=1 pytest tests/test_phase_l_live_infra.py -v` | **4 skipped by default** when opt-in flag unset |

#### Offline Benchmark Evidence ([benchmarks/results/benchmark_report.json](benchmarks/results/benchmark_report.json))

- **Deterministic RAG Quality (`N=10` fixture cases @ `K=5`):** Recall@5 **`0.6667`**, Precision@5 **`0.3817`**, MRR **`0.6333`**, Context-Assertion Overlap **`0.6673`** *(lexical proxy, not NLI)*.
- **Local Host Overhead (`N=30` offline iterations, excludes external LLM latency):** Multi-Agent Orchestration mean **`49.98 ms`** (`p99: 68.228 ms`), Hybrid RAG **`2.434 ms`**, Memory Search **`7.895 ms`**, AST Calculator **`0.016 ms`**. *(Not production SLO claims.)*
- **Invariants & Pricing Projections:** Tool budget (`10` allowed, `11th` blocked) & `3`-failure disablement `100%`; cross-scope memory leakage `0.0%`. Projected 1,070-token 3-turn cost per 1k runs: Gemini Flash `$0.1298`, GPT-4o-mini `$0.2595`, Groq Llama-3.3-70B `$0.6753`, OpenRouter Claude 3.5 Sonnet `$5.85`.

</details>

<details>
<summary><strong>6. Engineering Decisions (ADRs), Repository Tree &amp; Documentation Links</strong></summary>

#### Architecture Decision Records
- [ADR 001 — LangGraph StateGraph Orchestration](docs/decisions/001-langgraph-orchestration.md)
- [ADR 002 — Hybrid Native Tools & MCP](docs/decisions/002-mcp-tool-architecture.md)
- [ADR 003 — Hybrid RAG (ONNX + BM25 + RRF)](docs/decisions/003-hybrid-rag.md)
- [ADR 004 — Dual-Tier Memory & HITL Interrupts](docs/decisions/004-memory-and-hitl.md)
- [ADR 005 — Observability, Guardrails & Execution Replay](docs/decisions/005-observability-and-replay.md)

#### Complete Documentation Index
- **Overview & Architecture:** [docs/README.md](docs/README.md) · [System Architecture](docs/architecture/system-architecture.md) · [Runtime Flow](docs/architecture/runtime-flow.md) · [Component Map](docs/architecture/component-map.md) · [Diagrams](docs/architecture/diagrams.md)
- **API & Development:** [API Reference](docs/api/api-reference.md) · [API Overview](docs/api/overview.md) · [Local Setup](docs/development/setup.md) · [Configuration Reference](docs/development/configuration.md) · [Testing Strategy](docs/development/testing.md) · [Benchmarks Guide](docs/development/benchmarks.md) · [Canonical Demo](docs/development/canonical-demo.md)
- **Operations & Security:** [Deployment Guide](docs/operations/deployment.md) · [Health & Readiness](docs/operations/health-and-readiness.md) · [Troubleshooting](docs/operations/troubleshooting.md) · [Security Model](docs/security/security-model.md) · [Security Review](docs/security/security-review.md) · [Verification Register](docs/operations/outstanding-verification-register.md) · [Final Acceptance Report](docs/operations/final-project-acceptance-report.md)

</details>

---

## Limitations & Cloud Prerequisites

- **Cloud & IdP Provisioning:** Production TLS termination, edge WAF, external OIDC Identity Provider / JWT key rotation, Azure Container Apps / AKS infrastructure, and external OTLP trace collection (`OVR-04`, `OVR-06`, `OVR-07`) remain external deployment steps.
- **External LLM Dependencies:** Real LLM output requires valid credentials in `.env` (`OPENROUTER_API_KEY`, `GEMINI_API_KEY`, `GROQ_API_KEY`, or `OPENAI_API_KEY`); there is no automatic fallback to `mock`.
- **Telemetry Boundary:** Server-side OTel runs in-memory (`memory | console | none`); the `/telemetry` UI inspects browser-observed HTTP calls and backend correlation headers.

---

## Project Information

- **Repository:** [https://github.com/Karthik2509-git/multi-agent-orchestration-platform](https://github.com/Karthik2509-git/multi-agent-orchestration-platform)
- **Maintainer:** Karthik V ([pyproject.toml](pyproject.toml))
- **Active Branch:** `feature/final-verification-deployment-readiness`
