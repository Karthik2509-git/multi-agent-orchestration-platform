<div align="center">

<img src="docs/assets/multi-agent-platform-banner.png" alt="Multi-Agent AI Orchestration Platform Banner" width="100%" />

# Multi-Agent AI Orchestration Platform

**A full-stack, state-machine-driven AI orchestration platform built with LangGraph, FastAPI, Next.js 16, Hybrid RAG, Model Context Protocol (MCP), PostgreSQL checkpointing, ChromaDB semantic memory, Human-in-the-Loop governance, and OpenTelemetry.**

[![Python 3.12+](https://img.shields.io/badge/Python-3.12%2B-3776AB?style=flat-square&logo=python&logoColor=white)](pyproject.toml)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.110%2B-009688?style=flat-square&logo=fastapi&logoColor=white)](src/app/main.py)
[![LangGraph](https://img.shields.io/badge/LangGraph-StateGraph-4F46E5?style=flat-square)](src/app/orchestration/graph.py)
[![Next.js 16](https://img.shields.io/badge/Next.js-16%20%2B%20React%2019-0F172A?style=flat-square&logo=nextdotjs&logoColor=white)](frontend/package.json)
[![PostgreSQL & Chroma](https://img.shields.io/badge/Storage-PostgreSQL%2016%20%7C%20ChromaDB%20%7C%20Redis%207-1E293B?style=flat-square)](docker-compose.yml)
[![Tests](https://img.shields.io/badge/Verified-402%20Backend%20%7C%2028%20Frontend%20Tests-10B981?style=flat-square)](docs/development/testing.md)

[See It in Action](#02--see-it-in-action) • [Architecture](#04--architecture) • [Quickstart](#11--getting-started) • [Benchmarks](#10--benchmarks-and-evaluation) • [Documentation](#13--documentation)

</div>

---

## Table of Contents

- [01 — Product Introduction](#01--product-introduction)
- [02 — See It in Action](#02--see-it-in-action)
- [03 — Real Product Walkthrough](#03--real-product-walkthrough)
- [04 — Architecture](#04--architecture)
- [05 — How Agent Orchestration Works](#05--how-agent-orchestration-works)
- [06 — Core Engineering Capabilities](#06--core-engineering-capabilities)
- [07 — Technology Stack](#07--technology-stack)
- [08 — Engineering Decisions](#08--engineering-decisions)
- [09 — Testing and Verification](#09--testing-and-verification)
- [10 — Benchmarks and Evaluation](#10--benchmarks-and-evaluation)
- [11 — Getting Started](#11--getting-started)
- [12 — Repository Structure](#12--repository-structure)
- [13 — Documentation](#13--documentation)
- [14 — Security and Limitations](#14--security-and-limitations)
- [15 — Engineering Takeaways](#15--engineering-takeaways)
- [16 — Project Information](#16--project-information)

---

## 01 — Product Introduction

Prototype LLM scripts rely on fragile linear chains or unconstrained tool loops that fail unpredictably under real operational constraints: runaway agent cycles, unguarded SSRF/eval tool execution, loss of in-flight execution state across restarts, brittle dense-only retrieval, and client-side leakage of provider API keys.

The **Multi-Agent AI Orchestration Platform** engineers those failure modes out of the runtime:

- **Bounded Graph Control:** A LangGraph `StateGraph` supervisor dynamically dispatches specialist agents (`research`, `data`, `code`, `final`) within explicit step limits and typed shared state.
- **Defense-in-Depth Security:** Next.js acts strictly as a same-origin Backend-for-Frontend (BFF) proxy with HTTPOnly cookie forwarding, while FastAPI enforces JWT/OIDC authentication, RBAC, tiered Redis/PostgreSQL rate limiting, AST arithmetic parsing, DNS-pinned SSRF filtering, and per-run tool budgets.
- **Durable Oversight & Debugging:** Workflows checkpoint to PostgreSQL, pause at `approval_gate` via LangGraph `interrupt()` for human review, support time-travel fork/replay, and emit OpenTelemetry correlation headers (`X-Execution-ID`, `X-Trace-ID`).

---

## 02 — See It in Action

<div align="center">
  <img src="docs/assets/screenshots/workspace.png" alt="Command Workspace showing Task Composer, HITL Thread Gate, and LangGraph Topology" width="100%" />
  <p><em>Command Workspace (<code>/workspace</code>) running on the local Docker Compose stack: Multi-Agent Task Composer, exact-thread HITL inspection gate, and interactive LangGraph topology viewer.</em></p>
</div>

---

## 03 — Real Product Walkthrough

Every screenshot below was captured directly from the live containerized Next.js Studio + FastAPI backend (`1440×900` desktop viewport).

<table>
  <tr>
    <td width="50%" valign="top">
      <a href="docs/assets/screenshots/approvals.png">
        <img src="docs/assets/screenshots/approvals.png" alt="HITL Governance & Execution Replay Workspace" width="100%" />
      </a>
      <br />
      <strong>HITL Governance &amp; Execution Replay (<code>/approvals</code>)</strong><br />
      Inspect paused LangGraph checkpoints by <code>thread_id</code>, submit structured human review decisions (<code>approve</code>, <code>reject</code>, <code>modify</code>, <code>take_over</code>), or fork historical threads via Admin-only <code>POST /api/v1/orchestration/replay</code> with optional route/tool overrides.
    </td>
    <td width="50%" valign="top">
      <a href="docs/assets/screenshots/knowledge.png">
        <img src="docs/assets/screenshots/knowledge.png" alt="Knowledge & Memory RAG Workspace" width="100%" />
      </a>
      <br />
      <strong>Knowledge &amp; Memory Workspace (<code>/knowledge</code>)</strong><br />
      Upload documents (<code>.txt</code>, <code>.md</code>, <code>.pdf</code>, <code>.json</code>, <code>.csv</code> up to 10 MB) or raw text into ChromaDB, switch retrieval strategies (<code>rrf</code>, <code>weighted</code>, <code>semantic</code>, <code>bm25</code>), run grounded RAG Q&amp;A with source citations, and manage scoped semantic memories.
    </td>
  </tr>
  <tr>
    <td width="50%" valign="top">
      <a href="docs/assets/screenshots/capabilities.png">
        <img src="docs/assets/screenshots/capabilities.png" alt="Capabilities, Providers & Security Controls Workspace" width="100%" />
      </a>
      <br />
      <strong>Capabilities &amp; Security Controls (<code>/capabilities</code>)</strong><br />
      Read-only inspection of active LLM provider readiness (showing <code>openrouter/free</code> active without exposing secrets), MCP server connectivity, native guarded tool schemas, and enforced RBAC/SSRF controls.
    </td>
    <td width="50%" valign="top">
      <a href="docs/assets/screenshots/telemetry.png">
        <img src="docs/assets/screenshots/telemetry.png" alt="Runtime Telemetry & Correlation Workspace" width="100%" />
      </a>
      <br />
      <strong>Runtime Telemetry (<code>/telemetry</code>)</strong><br />
      Live browser-session request inspector displaying measured round-trip timings, <code>200</code>/error outcomes, rate-limit quota headers, and propagated <code>X-Execution-ID</code> / <code>X-Trace-ID</code> correlation headers returned by FastAPI.
    </td>
  </tr>
</table>

> [!NOTE]
> **Screenshot capture scope:** `workspace.png`, `approvals.png`, `knowledge.png`, `capabilities.png`, and `telemetry.png` were captured directly against the live stack. A dedicated `agent-execution.png` capture of a newly completed live OpenRouter run and an active paused approval payload are omitted here because the running container's upstream OpenRouter credential returned `AuthenticationError` during capture; the topology graph reconstructs visited nodes post-execution from `agents_used`, `status`, and `pending_approval`.

---

## 04 — Architecture

```mermaid
flowchart LR
    Browser["Browser Client<br/>127.0.0.1:3001"] -->|"Same-origin JSON / Multipart<br/>(Origin & Sec-Fetch-Site validated)"| NextBFF["Next.js 16 App Router + BFF<br/>(/workspace, /approvals, /knowledge,<br/>/capabilities, /telemetry, /api/proxy/*)"]
    NextBFF -->|"http://backend:8000<br/>HTTPOnly Bearer + X-Execution-ID"| FastAPI["FastAPI REST API (22 paths / 25 ops)<br/>Auth (JWT/OIDC/Dev) · RBAC · Rate Limiter"]

    FastAPI --> Graph["LangGraph StateGraph<br/>Checkpointed Workflow"]
    FastAPI --> RAG["Hybrid RAG Service<br/>Chroma Dense + BM25 + RRF"]
    FastAPI --> MemSvc["Semantic Memory Service<br/>Scope Isolation + Consolidation"]
    FastAPI --> Replay["ReplayService<br/>Fork & State Override"]

    subgraph Orchestration["LangGraph Execution Engine"]
        MemPre["memory_retrieval"] --> Sup["Supervisor Agent<br/>(JSON Route + Step Guard)"]
        Sup -->|"research"| Res["Research Agent"]
        Sup -->|"data"| Data["Data Agent"]
        Sup -->|"code"| Code["Code Agent (Non-Exec)"]
        Res --> Sup
        Data --> Sup
        Code --> Sup
        Sup -->|"final / review"| Gate["approval_gate<br/>(LangGraph interrupt)"]
        Gate -->|"approved / resumed"| Final["Final Agent<br/>(Synthesis + Memory Extract)"]
    end

    Graph --> MemPre
    Res & Data & Code --> Registry["Guarded ToolRegistry<br/>Budget: 10 · Fail Limit: 3"]
    Registry --> Native["Native Tools<br/>Calculator (AST) · SafeHTTP (SSRF) · KnowledgeSearch"]
    Registry --> MCP["MCPToolAdapter<br/>FastMCP Client/Server"]

    Graph <--> PG[("PostgreSQL 16<br/>AsyncPostgresSaver + Ownership")]
    RAG <--> ChromaRAG[("ChromaDB<br/>knowledge_base")]
    MemSvc <--> ChromaMem[("ChromaDB<br/>agent_memory")]
    FastAPI <--> Redis[("Redis 7<br/>Revocation + Rate Limits")]
    FastAPI -.-> OTel["OpenTelemetry<br/>Spans · Metrics · Cost · Redaction"]
```

---

## 05 — How Agent Orchestration Works

1. **Pre-execution Context (`memory_retrieval`):** Loads top-$K$ scoped memories from `ChromaMemoryStore` before planning begins.
2. **Dynamic Routing (`supervisor`):** `SupervisorAgent` inspects task state and `agent_results` and outputs a structured routing JSON decision (`research`, `data`, `code`, or `final`), enforcing `MAX_ORCHESTRATION_STEPS = 8`.
3. **Specialist Execution & Tool Invocation:**
   - `ResearchAgent`: Pre-fetches explicitly referenced `https?://` URLs via `SafeHTTPGetTool` (when allowlisted and permitted) and invokes `http_get` / `knowledge_search` / MCP schemas once per hop.
   - `DataAgent`: Invokes `CalculatorTool` (safe AST math evaluator) and registry tools for quantitative tasks.
   - `CodeAgent`: Performs static code/design synthesis with tool-registry access and explicitly never executes shell commands or untrusted code.
4. **Human-in-the-Loop Interruption (`approval_gate`):** Pauses execution cleanly via LangGraph `interrupt()` when `require_human_review=true`, supervisor confidence drops below `0.65`, specialist retry count hits `HITL_MAX_SPECIALIST_RETRIES` (`2`), or an escalation rule triggers — returning `status: "interrupted"` with the exact `thread_id`. Resuming via `POST /api/v1/hitl/resume/{thread_id}` accepts `approve`, `reject`, `modify`, or `take_over`.
5. **Final Synthesis & Memory Persistence (`final`):** `FinalAgent` synthesizes specialist findings (without further tool calls), persists deterministic post-task strategy/preference memories into `agent_memory`, and returns the typed response with correlation headers.

---

## 06 — Core Engineering Capabilities

<details>
<summary><strong>Explore all 11 implemented platform subsystems (click to expand)</strong></summary>

1. **Multi-Agent Coordination ([src/app/orchestration/graph.py](src/app/orchestration/graph.py)):** Directed cyclical `StateGraph` with typed `OrchestrationState`, loop ceiling (`MAX_ORCHESTRATION_STEPS = 8`), and single-agent `ToolCallingAgent` mode (`AGENT_MAX_ITERATIONS = 5`) via `POST /api/v1/agent/run`.
2. **Guarded Tool Registry ([src/app/tools/registry.py](src/app/tools/registry.py)):** Enforces run-scoped call budgets (`MAX_TOOL_CALLS_PER_RUN = 10`), consecutive-failure circuit breaking (`TOOL_FAILURE_DISABLE_THRESHOLD = 3`), JSON size bounds (`64 KB` input / `1 MB` output), `tool:sensitive` / `mcp:execute` RBAC checks, AST-only arithmetic (`CalculatorTool`), and DNS-pinning/IP-filtering (`SafeHTTPGetTool`).
3. **Model Context Protocol (`MCP`) ([src/app/mcp/](src/app/mcp/)):** Built-in FastMCP reference tools (`mcp.local.calculator`, `mcp.local.text_stats`) adapted onto the unified `BaseTool` interface with explicit tool allowlisting (`MCP_ALLOWED_TOOLS`, disabled by default via `MCP_ENABLED=false`).
4. **Hybrid RAG Pipeline ([src/app/rag/](src/app/rag/)):** Streaming file validation (`.txt`, `.md`, `.pdf`, `.json`, `.csv`), `RecursiveChunker`, local ONNX embeddings (`all-MiniLM-L6-v2`, `384d`), mock (`64d`) or OpenAI (`1536d`), BM25 lexical scoring, Reciprocal Rank Fusion ($\alpha = 0.6$, $k = 60$), and grounded citation generation (`POST /api/v1/knowledge/query`).
5. **Dual-Tier Semantic Memory ([src/app/memory/](src/app/memory/)):** PostgreSQL / in-memory LangGraph working checkpoints paired with scoped Chroma `agent_memory`, composite ranking ($0.65\text{ sim} + 0.25\text{ imp} + 0.10\text{ recency}$), cosine deduplication (`MEMORY_CONSOLIDATION_THRESHOLD = 0.90`), and TTL cleanup.
6. **Durable Checkpointing ([src/app/memory/working_memory.py](src/app/memory/working_memory.py)):** `AsyncPostgresSaver` with self-healing `asyncio.Lock` pool recovery on `/api/v1/health` and ephemeral `MemorySaver` mode for local zero-DB testing.
7. **Human-in-the-Loop Governance ([src/app/hitl/](src/app/hitl/)):** Policy-driven `EscalationPolicy` gates, thread state inspection (`GET /api/v1/hitl/pending/{thread_id}`), and `Command(resume=...)` resumption.
8. **Execution Replay & Thread Forking ([src/app/replay/service.py](src/app/replay/service.py)):** Admin-only `POST /api/v1/orchestration/replay` supporting checkpoint restoration, branched thread forks, task/route overrides, and mock tool result injection.
9. **Auth, RBAC, Revocation & Rate Limiting ([src/app/auth/](src/app/auth/), [src/app/security/](src/app/security/)):** Fail-closed HS256+/RS256/ES256/EdDSA JWT and OIDC JWKS validation (`dev` bypass blocked in `APP_ENV=production`), resource ownership enforcement, SHA-256 `jti` revocation, and tiered sliding/fixed-window rate limiting backed by Redis 7 or PostgreSQL 16.
10. **OpenTelemetry Observability ([src/app/observability/](src/app/observability/)):** Span hierarchy (`orchestration.run`, `supervisor.decide_route`, `agent.execute`, `llm.call`, `tool.execute`, `rag.retrieve`), bounded-cardinality metrics, log/traceback secret redaction, `X-Execution-ID` / `X-Trace-ID` headers, and versioned pricing estimates (`MODEL_PRICING_REGISTRY`).
11. **Next.js 16 Operations Studio ([frontend/](frontend/)):** App Router dark-mode UI (`React 19`, `Tailwind CSS 4`, `@xyflow/react`, `Zustand`, `TanStack Query`, `Zod`) backed by a strict same-origin BFF (`validateSameOrigin`, `STUDIO_ALLOWED_ORIGINS`, `ALLOW_DEV_TOKEN_BINDING=false` in prod).

</details>

---

## 07 — Technology Stack

| Layer | Technologies | Repository Path |
|---|---|---|
| **Frontend & BFF** | Next.js 16 (App Router, `standalone`), React 19, TypeScript 5.9, Tailwind CSS 4, `@xyflow/react`, Zustand, TanStack Query, Zod | [frontend/](frontend/) |
| **API & Security** | FastAPI, Uvicorn, Pydantic v2 / `pydantic-settings`, `PyJWT[crypto]`, tiered rate limiter & SHA-256 revocation | [src/app/api/](src/app/api/), [src/app/auth/](src/app/auth/), [src/app/security/](src/app/security/) |
| **Orchestration & LLM** | LangGraph (`StateGraph`), `openai` SDK (`OpenRouter`, `Groq`, `OpenAI`), `google-genai` (`Gemini`), `MockLLMProvider` | [src/app/orchestration/](src/app/orchestration/), [src/app/llm/](src/app/llm/) |
| **Tools & Protocol** | Native `ToolRegistry`, AST `CalculatorTool`, SSRF-hardened `SafeHTTPGetTool`, `KnowledgeSearchTool`, `mcp` SDK v2 | [src/app/tools/](src/app/tools/), [src/app/mcp/](src/app/mcp/) |
| **RAG & Persistence** | ChromaDB (`knowledge_base`, `agent_memory`), ONNX `all-MiniLM-L6-v2`, `pypdf`, PostgreSQL 16 (`psycopg`, `langgraph-checkpoint-postgres`), Redis 7 | [src/app/rag/](src/app/rag/), [src/app/memory/](src/app/memory/) |
| **Observability & Quality** | OpenTelemetry SDK (`memory` \| `console` \| `none`), Pytest, Vitest, Ruff, ESLint, Docker & Compose v2 | [src/app/observability/](src/app/observability/), [tests/](tests/), [docker-compose.yml](docker-compose.yml) |

---

## 08 — Engineering Decisions

| Decision | Choice & Rationale | Architecture Record |
|---|---|---|
| **Directed Cyclical State Machine** | Adopted LangGraph `StateGraph` + `OrchestrationState` instead of linear chains or unbounded ReAct loops so routing stays inspectable, cycle-bounded, and pause/resume capable. | [ADR 001](docs/decisions/001-langgraph-orchestration.md) |
| **Hybrid Native + MCP Tools** | Kept core tools (`CalculatorTool`, `SafeHTTPGetTool`, `KnowledgeSearchTool`) in-process for low latency and strict guardrails while adapting external tools via `MCPToolAdapter`. | [ADR 002](docs/decisions/002-mcp-tool-architecture.md) |
| **Hybrid RRF Retrieval** | Combined local ONNX dense embeddings (`all-MiniLM-L6-v2`) with BM25 lexical scoring and Reciprocal Rank Fusion ($\alpha = 0.6$) for zero-cost offline precision without cross-encoder latency. | [ADR 003](docs/decisions/003-hybrid-rag.md) |
| **Dual-Tier Memory & HITL** | Separated transient PostgreSQL execution checkpoints from scoped long-term Chroma semantic memory, gating low-confidence or review-flagged actions with native `interrupt()`. | [ADR 004](docs/decisions/004-memory-and-hitl.md) |
| **Spans, Guardrails & Replay** | Built structured OTel spans with secret redaction, 10-call / 3-failure run guardrails, and checkpoint forking (`ReplayService`) for deterministic debugging. | [ADR 005](docs/decisions/005-observability-and-replay.md) |

---

## 09 — Testing and Verification

All automated regression suites passed against the current codebase on branch `feature/final-verification-deployment-readiness`:

| Verification Suite | Command Summary | Latest Verified Result |
|---|---|---|
| **Backend Test Suite (Offline)** | `pytest tests\ -ra --tb=short` *(mock LLM/embeddings, in-memory checkpointer)* | **402 passed, 0 failed, 4 skipped** (`406` collected in `98.93s`) |
| **Docker & Compose Config Tests** | `pytest tests\test_docker_config.py -v` | **4 passed** (`0.14s`) |
| **Python Lint & Formatting** | `ruff check src tests` & `ruff format --check src tests` | **Passed** (`exit 0`, `187` files formatted) |
| **Frontend Unit & Component Suite** | `pnpm typecheck`, `pnpm lint`, `pnpm test` (`vitest run`) | **Passed** (**9 files, 28 tests passed, 0 failed** in `18.14s`) |
| **Frontend Production Build** | `pnpm build` (`next build`, `output: "standalone"`) | **Passed** (**11/11 routes**, `.next/standalone/server.js` emitted) |
| **Compose Config Validation** | `docker compose config --quiet` (dev & prod overlay) | **Passed** (`exit 0` dev; `exit 0` prod with required secrets; rejects missing prod secrets with `exit 1`) |
| **Live Infrastructure Suite *(Opt-in)*** | `PHASE_L_LIVE_INFRA=1 pytest tests/test_phase_l_live_infra.py -v` | **4 skipped by default** (requires live Postgres 16 + Redis 7 test harness; live container stack verified healthy on host) |

---

## 10 — Benchmarks and Evaluation

Reproducible offline benchmark evidence is stored in [benchmarks/results/benchmark_report.json](benchmarks/results/benchmark_report.json) and documented in [docs/development/benchmarks.md](docs/development/benchmarks.md).

<details>
<summary><strong>View benchmark methodology, deterministic metrics, local framework timings &amp; cost projections</strong></summary>

1. **Deterministic Hybrid RAG Fixture Evaluation (`N = 10` curated cases @ `K = 5`):**
   - **Recall@5:** `0.6667` · **Precision@5:** `0.3817` · **MRR:** `0.6333` · **Context-Assertion Overlap:** `0.6673` *(lexical containment proxy, not NLI)*.
2. **Local Framework Overhead (`N = 30` iterations, `3` warmup, offline, excludes external LLM/network inference):**
   - Multi-Agent Orchestration: `49.98 ms` mean (`p50: 48.586 ms`, `p99: 68.228 ms`)
   - Hybrid RAG Retrieval: `2.434 ms` mean (`p50: 2.449 ms`, `p99: 3.82 ms`)
   - Semantic Memory Search: `7.895 ms` mean (`p50: 7.485 ms`, `p99: 10.622 ms`)
   - AST Calculator Tool: `0.016 ms` mean (`p50: 0.016 ms`, `p99: 0.018 ms`)
   - *These local host measurements characterize framework overhead only and are not production SLO claims.*
3. **Correctness & Isolation Invariants:**
   - Tool execution budget (`10` calls permitted, `11th` blocked) and `3`-consecutive-failure circuit breaker passed (`100%`).
   - Cross-scope semantic memory leakage across tested scopes: **`0.0%` leakage rate**.
4. **Versioned Token-Cost Projections (`1,070` tokens across a 3-turn canonical workload, `MODEL_PRICING_REGISTRY` v`2026-09-01-v1`):**
   - `gemini/gemini-2.5-flash`: `$0.1298` per 1k runs
   - `openai/gpt-4o-mini`: `$0.2595` per 1k runs
   - `groq/llama-3.3-70b-versatile`: `$0.6753` per 1k runs
   - `openrouter/anthropic/claude-3-5-sonnet`: `$5.85` per 1k runs

</details>

---

## 11 — Getting Started

### Prerequisites
- **Docker path:** Docker Desktop (Compose v2)
- **Local native path:** Python `3.11+` (`3.12` recommended), Node.js `24+`, `pnpm` (`10+`)

### Option A — Full-Stack Docker Compose (Windows PowerShell)

1. **Create `.env` from [.env.example](.env.example)** *(gitignored — never commit `.env` or bake secrets into images)*:
   ```powershell
   Copy-Item .env.example .env
   ```
   Configure your provider and local development origin in `.env` (keep `MEMORY_DEFAULT_TTL_SECONDS` commented out unless set to an integer):
   ```ini
   LLM_PROVIDER="openrouter"
   OPENROUTER_API_KEY="<your-openrouter-key>"
   OPENROUTER_MODEL="openrouter/free"

   # Local Docker dev bypass & port 3001 BFF origin
   AUTH_MODE="dev"
   AUTH_DEV_BYPASS_ENABLED=true
   NEXT_PUBLIC_STUDIO_AUTH_HINT="dev"
   STUDIO_ALLOWED_ORIGINS="http://localhost:3001,http://127.0.0.1:3001"
   ```

2. **Build and start all four services (`frontend`, `backend`, `postgres`, `redis`):**
   ```powershell
   docker compose up -d --build
   ```

3. **Access the running platform:**
   - **Frontend Studio UI:** [http://127.0.0.1:3001](http://127.0.0.1:3001)
   - **Backend Readiness Probe:** [http://127.0.0.1:8000/api/v1/health](http://127.0.0.1:8000/api/v1/health)
   - **Backend OpenAPI Docs *(non-prod)*:** [http://127.0.0.1:8000/docs](http://127.0.0.1:8000/docs)
   - **Host DB / Cache Ports:** PostgreSQL `127.0.0.1:5432`, Redis `127.0.0.1:6380` *(internal container port remains `6379`)*

4. **Logs, restart & clean shutdown (preserving `postgres_data`, `redis_data`, and `chroma_data`):**
   ```powershell
   docker compose logs -f frontend backend
   docker compose restart frontend backend
   docker compose down
   ```

### Option B — Local Native Processes Without Docker (Offline Mock or OpenRouter)

```powershell
# 1. Python virtual environment & dependencies
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt

# 2. Run FastAPI backend (port 8000) in offline mock mode
$env:LLM_PROVIDER="mock"; $env:RAG_EMBEDDING_PROVIDER="mock"; $env:CHECKPOINT_BACKEND="memory"
$env:AUTH_MODE="dev"; $env:AUTH_DEV_BYPASS_ENABLED="true"; $env:REDIS_URL=""
.\.venv\Scripts\python.exe -m uvicorn --app-dir src app.main:app --host 127.0.0.1 --port 8000

# 3. In a second terminal, run Next.js frontend (port 3000)
Set-Location frontend
pnpm install --frozen-lockfile
$env:FASTAPI_INTERNAL_URL="http://127.0.0.1:8000"; $env:NEXT_PUBLIC_STUDIO_AUTH_HINT="dev"
pnpm dev
```

<details>
<summary><strong>Production Compose overlay requirements (<code>docker-compose.prod.yml</code>)</strong></summary>

Running `docker compose -f docker-compose.yml -f docker-compose.prod.yml up -d --build` removes host ports (`ports: !reset []`) from `backend`, `postgres`, and `redis`, enforces `APP_ENV=production`, `AUTH_DEV_BYPASS_ENABLED=false`, `ALLOW_DEV_TOKEN_BINDING=false`, and `TELEMETRY_RECORD_PAYLOADS=false`, and requires non-empty runtime values for:
- `POSTGRES_PASSWORD` (rejects `postgres_dev_password` / `changeme_in_production`)
- `CORS_ORIGINS` (rejects `"*"`) and `STUDIO_ALLOWED_ORIGINS`
- `AUTH_MODE="jwt"` with `JWT_SECRET_KEY` (≥ 32 chars) or `JWT_PUBLIC_KEY`, **or** `AUTH_MODE="oidc"` with `OIDC_ISSUER` and `OIDC_AUDIENCE`
- Real active LLM credentials (`OPENROUTER_API_KEY`, `GEMINI_API_KEY`, `GROQ_API_KEY`, or `OPENAI_API_KEY`)

</details>

---

## 12 — Repository Structure

```text
multi-agent-orchestration-platform/
├── .env.example                 # Root environment template (backend + Compose interpolation)
├── Dockerfile                   # Backend multi-stage Python 3.12-slim non-root container
├── docker-compose.yml           # Local full-stack orchestration (frontend, backend, postgres, redis)
├── docker-compose.prod.yml      # Production Compose hardening overlay
├── pyproject.toml               # Python metadata, pytest markers, and Ruff config
├── requirements.txt             # Runtime Python dependencies
├── requirements-dev.txt         # Dev & test Python dependencies
├── frontend/                    # Next.js 16 Studio UI & same-origin BFF
│   ├── Dockerfile               # Node 24-slim multi-stage standalone runtime container
│   ├── .env.example             # Frontend BFF non-secret environment template
│   ├── next.config.ts           # Next.js standalone build configuration
│   └── src/
│       ├── app/(studio)/        # App Router pages (/workspace, /approvals, /knowledge, /capabilities, /telemetry)
│       ├── app/api/             # Same-origin BFF proxy (/api/proxy/[...path]) & HTTPOnly cookie handlers
│       ├── components/          # Workspace panels, React Flow graph, HITL, RAG, capabilities & telemetry UI
│       └── lib/                 # Zod API schemas, telemetry client, server CSRF/origin validation
├── src/app/                     # FastAPI backend domain packages
│   ├── agents/                  # Supervisor, Research, Data, Code, Final & ToolCallingAgent
│   ├── api/v1/endpoints/        # 22 unique URI paths / 25 REST operations
│   ├── auth/ & security/        # JWT/OIDC verification, RBAC, ownership, SHA-256 revocation & rate limits
│   ├── core/                    # Typed Pydantic Settings & redacting JSON/structured logging
│   ├── hitl/                    # Escalation policies & LangGraph interrupt/resume service
│   ├── llm/                     # Provider factory & OpenRouter, Gemini, Groq, OpenAI, Mock adapters
│   ├── mcp/                     # FastMCP server, client & ToolRegistry adapter
│   ├── memory/                  # PostgreSQL checkpointer & scoped Chroma semantic memory
│   ├── observability/           # OpenTelemetry tracing, bounded metrics & token pricing registry
│   ├── orchestration/           # LangGraph StateGraph builder & node wiring
│   ├── rag/                     # Document loaders, chunking, ONNX/OpenAI/Mock embeddings & Hybrid RRF
│   ├── replay/                  # Checkpoint fork & state override engine
│   └── tools/                   # Guarded ToolRegistry, AST calculator, SSRF HTTP tool & KnowledgeSearch
├── benchmarks/                  # Offline RAG evaluation, latency & invariant benchmark suite
├── demo/data/                   # Canonical offline demo fixtures
├── docs/                        # Architecture, ADRs (001–005), API reference, ops reports & assets
├── scripts/                     # Canonical demo runner, deployment verifier & host infra checks
└── tests/                       # 406 backend Pytest cases (402 offline + 4 opt-in live-infra)
```

---

## 13 — Documentation

| Area | Document | Description |
|---|---|---|
| **Index** | [Documentation Home](docs/README.md) | Complete engineering documentation navigation |
| **Architecture** | [System Architecture](docs/architecture/system-architecture.md) · [Overview](docs/architecture/overview.md) · [Runtime Flow](docs/architecture/runtime-flow.md) · [Component Map](docs/architecture/component-map.md) · [Diagrams](docs/architecture/diagrams.md) | Code-grounded architecture, sequence diagrams, and state flows |
| **Decisions** | [ADR 001](docs/decisions/001-langgraph-orchestration.md) · [ADR 002](docs/decisions/002-mcp-tool-architecture.md) · [ADR 003](docs/decisions/003-hybrid-rag.md) · [ADR 004](docs/decisions/004-memory-and-hitl.md) · [ADR 005](docs/decisions/005-observability-and-replay.md) | Architectural choices and trade-offs across orchestration, MCP, RAG, HITL, and OTel |
| **API Spec** | [Authoritative API Reference](docs/api/api-reference.md) · [API Overview](docs/api/overview.md) | Endpoints, auth boundaries, schemas, and correlation headers |
| **Development** | [Local Setup](docs/development/setup.md) · [Configuration Reference](docs/development/configuration.md) · [Testing Strategy](docs/development/testing.md) · [Canonical Demo](docs/development/canonical-demo.md) · [Benchmarks](docs/development/benchmarks.md) | Environment setup, LLM provider configuration, tests, and benchmarks |
| **Operations** | [Deployment & Compose](docs/operations/deployment.md) · [Health & Readiness](docs/operations/health-and-readiness.md) · [Troubleshooting](docs/operations/troubleshooting.md) · [Outstanding Register](docs/operations/outstanding-verification-register.md) · [Acceptance Report](docs/operations/final-project-acceptance-report.md) | Container operations, self-healing readiness, diagnostics, and closure status |
| **Security** | [Security Model](docs/security/security-model.md) · [Security Review & Threat Model](docs/security/security-review.md) | Threat model, SSRF pinning, auth/RBAC, rate limits, and redaction |

---

## 14 — Security and Limitations

1. **Production Identity & Cloud Provisioning:** `APP_ENV=production` fails closed unless strong `POSTGRES_PASSWORD`, explicit `CORS_ORIGINS` / `STUDIO_ALLOWED_ORIGINS`, and valid `jwt` (`JWT_SECRET_KEY >= 32` or `JWT_PUBLIC_KEY`) or `oidc` (`OIDC_ISSUER` + `OIDC_AUDIENCE`) settings are supplied. External OIDC IdP provisioning, TLS ingress/WAF, and cloud target deployment (e.g., Azure Container Apps / AKS) remain external deployment prerequisites.
2. **Telemetry Export Boundary:** `TELEMETRY_EXPORTER` supports `memory | console | none`; external OTLP collector forwarding is not wired by default (`OVR-07`), and `TelemetryWorkspace` displays browser-captured HTTP telemetry rather than raw server-side OTel spans.
3. **LLM Nondeterminism & Single-Pass Specialist Hops:** Live external LLM calls (`openrouter`, `gemini`, `groq`, `openai`) introduce upstream rate-limit and output variability unless replayed with mocked tool overrides. Within `StateGraph`, each specialist (`research`, `data`, `code`) executes one LLM pass and appends tool outputs for `FinalAgent` synthesis, whereas `POST /api/v1/agent/run` (`ToolCallingAgent`) iterates up to `AGENT_MAX_ITERATIONS` (`5`).
4. **Prompt-Injection Boundary:** Structural controls (AST math parsing, DNS/IP SSRF allowlisting, payload caps, 10-call budgets, RBAC `tool:sensitive` / `mcp:execute` checks) limit execution blast radius but do not run a separate prompt-injection classifier model.

---

## 15 — Engineering Takeaways

- **State Machines over Ad-Hoc Loops:** Enforcing typed state transitions, step budgets, and checkpointed interrupts via LangGraph turns agent orchestration into debuggable, replayable infrastructure.
- **Same-Origin BFF Isolation:** Terminating browser mutations at Next.js with strict `Origin` / `Sec-Fetch-Site` validation and HTTPOnly cookies keeps LLM keys and backend internals off the client surface.
- **Honest Verification Boundaries:** Separating offline deterministic fixture tests (`402` backend + `28` frontend) from host-specific latency benchmarks and external cloud prerequisites establishes verifiable confidence without inflated claims.

---

## 16 — Project Information

- **Repository:** [https://github.com/Karthik2509-git/multi-agent-orchestration-platform](https://github.com/Karthik2509-git/multi-agent-orchestration-platform)
- **Author:** Karthik V ([pyproject.toml](pyproject.toml))
- **Active Development Branch:** `feature/final-verification-deployment-readiness`

---

<div align="center">
<sub>Built with FastAPI, LangGraph, Next.js 16, PostgreSQL 16, ChromaDB, Redis 7, MCP, and OpenTelemetry.</sub>
</div>
