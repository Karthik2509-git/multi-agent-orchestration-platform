# Multi-Agent AI Orchestration Platform

A production-grade, modular backend system engineered to coordinate specialized autonomous agents, standardized tool ecosystems, hybrid retrieval (RAG), persistent memory, human oversight, and execution replay.

---

## 🏛️ System Overview

The **Multi-Agent AI Orchestration Platform** provides an enterprise-ready reference architecture for complex, multi-agent AI systems. Rather than relying on simple linear prompt chains or unconstrained autonomous loops, the platform employs **LangGraph StateGraph** to enforce directed state machines, cycle limits, and durable checkpointing.

Specialized agents (Research, Data, Code, and Final Synthesis) operate under the dynamic supervision of a Supervisor agent, executing tools through a hardened execution registry equipped with call budgets, run-scoped tool failure isolation, and SSRF defenses.

```mermaid
graph TD
    Client["Client / External Consumer"] -->|HTTP / JSON| API["FastAPI REST API Layer<br/>(22 Paths / 25 Operations)"]

    subgraph Core Services
        API --> HealthService["HealthService<br/>(Liveness & Self-Healing Readiness)"]
        API --> AgentService["AgentService<br/>(Single Agent + Tool Registry)"]
        API --> OrchestrationService["OrchestrationService<br/>(LangGraph Coordinator)"]
        API --> RAGService["RAGService<br/>(Hybrid Ingestion & Search)"]
        API --> MemoryService["MemoryService<br/>(Chroma Semantic Store)"]
        API --> MCPService["MCPService<br/>(Server & Client Adapter)"]
        API --> ReplayService["ReplayService<br/>(Thread Fork & State Override)"]
    end

    subgraph LangGraph Orchestration Engine
        OrchestrationService --> Supervisor["Supervisor Agent<br/>(Intent Classification & Plan)"]
        Supervisor -->|Route| ResearchAgent["Research Agent<br/>(Web & Doc Search)"]
        Supervisor -->|Route| DataAgent["Data Agent<br/>(Arithmetic & Stats)"]
        Supervisor -->|Route| CodeAgent["Code Agent<br/>(Static Code Synthesis)"]
        Supervisor -->|Synthesize| FinalAgent["Final Agent<br/>(Answer Aggregation)"]

        Supervisor -.->|Sensitive / Low Confidence| ApprovalGate["ApprovalGate Node<br/>(LangGraph interrupt)"]
    end

    subgraph Tool & Extension Ecosystem
        ResearchAgent --> ToolRegistry["Tool Registry<br/>(Guarded Execution)"]
        DataAgent --> ToolRegistry

        ToolRegistry --> NativeTools["Native Tools<br/>• Calculator (AST)<br/>• HTTP GET (SSRF-Hardened)"]
        ToolRegistry --> RAGTool["Knowledge Search Tool<br/>(Hybrid RAG)"]
        ToolRegistry --> MCPAdapter["MCP Tool Adapter<br/>(Local MCP Tools)"]
    end

    subgraph State, Memory & Persistence
        ApprovalGate -.-> Checkpointer["LangGraph Checkpointer<br/>(AsyncPostgresSaver / MemorySaver)"]
        OrchestrationService --> Checkpointer
        OrchestrationService --> LongTermMemory["Long-Term Semantic Memory<br/>(Chroma: agent_memory)"]
        RAGService --> VectorStore["Vector Store<br/>(Chroma: knowledge_base)"]
    end

    subgraph Observability & Guardrails
        API -.-> OTel["OpenTelemetry Tracing<br/>(Spans & Context Propagation)"]
        ToolRegistry -.-> Guardrails["Tool Guardrails<br/>(Budget: 10 calls, Failures: 3, Payload limits)"]
        OrchestrationService -.-> CostTracker["Cost Tracker<br/>(Per-Model Token Accounting)"]
    end
```

---

## ⚡ Core Capabilities

- **State-Machine Orchestration**: Directed multi-agent collaboration with explicit loop limits (`MAX_ITERATIONS = 10`) and dynamic replanning via LangGraph.
- **Provider-Agnostic LLM Layer**: Unified interface supporting OpenRouter, Google Gemini, Groq, local models, and a deterministic offline Mock provider.
- **Provider-Agnostic LLM Layer**: Unified interface supporting OpenRouter, Google Gemini, Groq, OpenAI, and a deterministic offline Mock provider (`mock`).
- **Model Context Protocol (MCP)**: Native integration with Anthropic's MCP specification, allowing dynamic tool discovery and execution via local or external MCP servers.
- **Hybrid Retrieval-Augmented Generation (RAG)**: Multi-format parsing (`.txt`, `.md`, `.pdf`), local ONNX dense embeddings (`all-MiniLM-L6-v2`), BM25 lexical search, and Reciprocal Rank Fusion (RRF $\alpha=0.6$).
- **Dual-Tier Memory**:
  - *Working Memory*: Thread execution history and scratchpads persisted to PostgreSQL via LangGraph's `AsyncPostgresSaver` (or in-memory `MemorySaver`).
  - *Long-Term Semantic Memory*: Persistent knowledge stored in Chroma (`agent_memory`), featuring entity extraction, cosine deduplication ($>0.85$), TTL sweeps, and composite ranking ($0.65\text{sim} + 0.25\text{imp} + 0.10\text{recency}$).
- **Human-in-the-Loop (HITL)**: Native LangGraph `interrupt()` gates triggered by sensitive actions or low supervisor confidence ($<0.65$), supporting asynchronous thread inspection and resumption.
- **Execution Replay & Time-Travel Debugging**: Historical checkpoint restoration, thread branching (`fork=True`), and mock tool injection for regression analysis.
- **Defense-in-Depth Security**: SSRF & DNS-rebinding protection on HTTP requests, AST-based arithmetic parsing without `eval()`, non-executing CodeAgent persona, payload size limits, and consecutive-failure tool disablement.
- **Distributed Observability**: OpenTelemetry spans across endpoints, graph steps, agent reasoning, and tool calls, complemented by token cost calculation and latency metrics.
- **Self-Healing Infrastructure**: Asynchronous connection pool re-initialization ensuring zero-downtime recovery when downstream databases start up out-of-order.

---

## 🛠️ Technology Stack

| Layer | Technology | Purpose |
|---|---|---|
| **Language & Runtime** | Python 3.12 (compatible with 3.11+) | Core platform programming language |
| **Web Framework** | FastAPI 0.110+, Uvicorn | High-performance ASGI REST API |
| **Orchestration** | LangGraph, LangChain Core | Cyclical state graphs, supervisor routing, checkpointing |
| **Data Validation** | Pydantic v2, Pydantic Settings | Typed request/response models and environment validation |
| **Tool Protocol** | Model Context Protocol (MCP) SDK v2 | Standardized tool discovery and execution |
| **Vector Database** | Chroma DB | Persistent embedding storage for RAG and semantic memory |
| **Embeddings** | ONNX Runtime (`all-MiniLM-L6-v2`) | Local, offline, zero-cost semantic embedding generation |
| **Relational Storage** | PostgreSQL 16 (`psycopg`, `psycopg-pool`) | Durable LangGraph checkpointing, ownership, and shared security store fallback |
| **Shared Security Store / Cache** | Redis 7 (async RESP2 TCP client) | Distributed JWT revocation & tiered API rate limiting (marked `non_critical` on `/api/v1/health`) |
| **Observability** | OpenTelemetry Python SDK | Distributed tracing, context propagation, bounded metrics & log redaction |
| **Testing & Quality** | Pytest, Pytest-Asyncio, AnyIO, Ruff | 402 offline tests + 4 live-infra tests (406 total), static analysis, code formatting |
| **Containerization** | Docker, Docker Compose | Production non-root container and coordinated service stack |

---

## 📂 Repository Structure

```
multi-agent-orchestration-platform/
├── .dockerignore                 # Container build exclusions (.git, .venv, caches)
├── .env.example                  # Complete environment variable template
├── Dockerfile                    # Secure Python 3.12-slim image (non-root appuser)
├── docker-compose.yml            # Coordinated backend, PostgreSQL, and Redis stack
├── pyproject.toml                # Project packaging and Ruff configuration
├── requirements.txt              # Pinned production dependencies
├── requirements-dev.txt          # Development, testing, and linting dependencies
├── README.md                     # Project overview and documentation index
├── benchmarks/
│   ├── README.md                 # Benchmark methodology and reproducibility notes
│   └── results/benchmark_report.json
├── demo/
│   └── data/                     # Canonical demo fixtures
├── docs/                         # Comprehensive engineering documentation
│   ├── README.md                 # Documentation navigation index
│   ├── architecture/             # System overview, runtime flow, component map, diagrams
│   ├── api/                      # Authoritative REST API specification (22 paths / 25 ops)
│   ├── development/              # Setup, configuration inventory, testing strategy
│   ├── operations/               # Deployment, OVR, Phase I–M reports, maintenance backlog
│   ├── security/                 # Threat model, SSRF protection, guardrails, Auth/RBAC
│   └── decisions/                # Architectural Decision Records (ADRs 001–005)
├── frontend/                     # Next.js App Router Studio UI & BFF proxy (`/`, `/approvals`, `/knowledge`, `/capabilities`, `/telemetry`)
├── scripts/
│   ├── run_demo.py               # Canonical end-to-end demonstration
│   ├── verification/             # Host infrastructure verification script (`verify_infra.ps1`)
│   └── verify_deployment.py      # Deployment verification and smoke test
├── src/
│   └── app/
│       ├── main.py               # FastAPI application factory, lifespan, CORS, rate-limit middleware
│       ├── api/                  # REST API routers and route controllers
│       ├── auth/                 # OIDC/JWT validation, revocation, RBAC, and resource ownership
│       ├── security/             # Redis/Postgres/Memory security storage & tiered rate limiting
│       ├── agents/               # Supervisor and specialist agent personas (Research, Data, Code, Final)
│       ├── orchestration/        # LangGraph StateGraph, typed state, node routing
│       ├── llm/                  # Multi-provider LLM abstraction (OpenRouter, Gemini, Groq, OpenAI, Mock)
│       ├── tools/                # Native tools (Calculator, SafeHTTP, RAG) and guarded registry
│       ├── mcp/                  # MCP Client, reference Server, and Tool Adapter
│       ├── rag/                  # Document parsing, recursive chunking, BM25 + ONNX hybrid retrieval
│       ├── memory/               # PostgreSQL working memory checkpointer and Chroma semantic store
│       ├── hitl/                 # Action approval policies, gating nodes, and resume handlers
│       ├── observability/        # OpenTelemetry tracing, system metrics, token pricing calculator
│       ├── evaluation/           # Offline evaluation framework and benchmark dataset runner
│       ├── replay/               # Checkpoint restoration, thread fork, and state override engine
│       ├── services/             # Cross-cutting business logic services
│       ├── core/                 # Typed configuration and structured logging
│       └── models/               # Domain Pydantic schemas and data contracts
└── tests/                        # Automated unit, API, service-backed, E2E, and live infra tests
```

---

## 🔌 API Surface Summary

The application exposes **22 unique URI paths** representing **25 HTTP operations**:

| Domain | Method | Endpoint Path | Description |
|---|---|---|---|
| **Health** | `GET` | `/health` | Lightweight process liveness probe |
| **Health** | `GET` | `/api/v1/health` | Comprehensive readiness probe with self-healing checks |
| **Auth** | `POST` | `/api/v1/auth/revoke` | Revoke active bearer/cookie JWT or (Admin) explicit `jti` |
| **Agent** | `POST` | `/api/v1/agent/run` | Execute single tool-calling agent |
| **Orchestration** | `POST` | `/api/v1/orchestration/run` | Execute multi-agent LangGraph workflow |
| **Orchestration** | `POST` | `/api/v1/orchestration/replay` | Time-travel replay or fork from checkpoint |
| **HITL** | `GET` | `/api/v1/hitl/pending/{thread_id}` | Inspect paused thread requiring approval |
| **HITL** | `POST` | `/api/v1/hitl/resume/{thread_id}` | Submit human approval decision to resume |
| **Knowledge** | `POST` | `/api/v1/knowledge/documents` | Ingest raw text document into knowledge base |
| **Knowledge** | `GET` | `/api/v1/knowledge/documents` | List indexed documents |
| **Knowledge** | `POST` | `/api/v1/knowledge/documents/upload` | Multipart file upload (`.txt`, `.md`, `.pdf`) |
| **Knowledge** | `DELETE` | `/api/v1/knowledge/documents/{id}` | Delete document and vector chunks |
| **Knowledge** | `POST` | `/api/v1/knowledge/search` | Execute hybrid search (dense + BM25 + RRF) |
| **Knowledge** | `POST` | `/api/v1/knowledge/query` | RAG query returning synthesized answer |
| **Knowledge** | `GET` | `/api/v1/knowledge/stats` | Retrieve vector store statistics |
| **Memory** | `POST` | `/api/v1/memory` | Create new semantic long-term memory |
| **Memory** | `GET` | `/api/v1/memory` | List semantic memories by scope |
| **Memory** | `GET` | `/api/v1/memory/{id}` | Get memory item by ID |
| **Memory** | `DELETE` | `/api/v1/memory/{id}` | Delete memory item by ID |
| **Memory** | `POST` | `/api/v1/memory/search` | Semantic search with composite ranking |
| **Memory** | `POST` | `/api/v1/memory/consolidate` | Deduplicate vectors and purge expired TTL items |
| **Memory** | `GET` | `/api/v1/memory/stats` | Retrieve memory item metrics per scope |
| **MCP** | `GET` | `/api/v1/mcp/health` | Check status of local MCP server |
| **MCP** | `GET` | `/api/v1/mcp/tools` | List registered MCP tools and schemas |
| **LLM** | `GET` | `/api/v1/llm/providers` | Query active LLM provider and available models |

*Detailed request and response schemas are documented in [docs/api/overview.md](docs/api/overview.md).*

---

## 🚀 Quickstart & Local Setup

### 1. Prerequisites
- Python 3.11, 3.12, or 3.13
- Git

### 2. Installation
```bash
# Clone repository
git clone https://github.com/Karthik2509-git/multi-agent-orchestration-platform.git
cd multi-agent-orchestration-platform

# Create and activate virtual environment
python -m venv .venv

# On Linux/macOS:
source .venv/bin/activate
# On Windows (PowerShell):
.venv\Scripts\Activate.ps1

# Install runtime and development dependencies
pip install --upgrade pip
pip install -r requirements-dev.txt
```

### 3. Configure Environment
```bash
cp .env.example .env
```
By default, configure `.env` for **offline local testing** (`CHECKPOINT_BACKEND=memory`, explicit local dev auth opt-in):
```ini
LLM_PROVIDER=mock
CHECKPOINT_BACKEND=memory
AUTH_MODE=dev
AUTH_DEV_BYPASS_ENABLED=true
RAG_EMBEDDING_PROVIDER=mock
RAG_PERSIST_DIRECTORY=./data/chroma
MEMORY_PERSIST_DIRECTORY=./data/chroma_memory
```
When `CHECKPOINT_BACKEND=memory`, the platform uses an in-memory `MemorySaver` checkpointer without requiring PostgreSQL. In `APP_ENV=production`, `AUTH_MODE=dev` and `AUTH_DEV_BYPASS_ENABLED=true` are rejected at startup.

### 4. Run the Development Server
```bash
python -m uvicorn src.app.main:app --host 127.0.0.1 --port 8000 --reload
```
Access the interactive documentation:
- **Swagger UI**: [http://127.0.0.1:8000/docs](http://127.0.0.1:8000/docs)
- **ReDoc**: [http://127.0.0.1:8000/redoc](http://127.0.0.1:8000/redoc)

---

## 🎬 Canonical Demo

The repository includes a single canonical demonstration script showcasing the platform's major capabilities as a coherent end-to-end engineering walkthrough, while keeping subsystem boundaries explicit rather than artificially coupling unrelated operations into a single execution. It exercises multi-agent coordination, guarded AST tool execution, hybrid RAG retrieval, semantic memory with scope isolation, Human-in-the-Loop approval gating, OpenTelemetry tracing and telemetry attribute redaction, retrieval evaluation metrics, and time-travel execution replay.

- **Offline & Zero-Cost**: 100% Offline, Deterministic Workflow Verification via the built-in `MockLLMProvider` and mock embeddings (no paid API keys, external networks, or Docker daemon required).
- **Single Command Execution**:
  ```bash
  python scripts/run_demo.py
  ```
- **Execution Time**: ~1-2 seconds across all 8 stages with clear pass/fail status.

*Detailed scenario architecture, stage explanations, and reproducibility guidelines are documented in [docs/development/canonical-demo.md](docs/development/canonical-demo.md).*

---

## 🧪 Testing & Verification

The test suite is built for **100% offline determinism** without external network calls or paid API keys.

```bash
# Run offline test suite
pytest tests/ -q

# Run live Postgres 16 / Redis 7 / multi-instance integration tests (requires running containers)
PHASE_L_LIVE_INFRA=1 pytest tests/test_phase_l_live_infra.py -v

# Run code style and format checks
ruff check .
ruff format --check .
```

Verified test suite status:
- **Offline suite** (`.venv` Python `3.14.3` & Docker `python:3.12-slim` `3.12.16`): **402 passed, 4 skipped** (`test_phase_l_live_infra.py` skipped unless `PHASE_L_LIVE_INFRA=1` is set).
- **Live infrastructure suite** (`PHASE_L_LIVE_INFRA=1` against PostgreSQL 16 + Redis 7 + two-process Uvicorn): **4 passed** under both `Python 3.12.16` and `Python 3.14.3`.

*Detailed test organization and methodology are documented in [docs/development/testing.md](docs/development/testing.md).*

---

## 📊 Benchmarks & Engineering Evidence

The platform provides a standalone benchmark runner executing 100% offline with deterministic evaluation/invariant suites and variable local runtime measurements, producing verifiable engineering evidence without external API calls or inflated marketing metrics:

- **Deterministic Retrieval Evaluation**: Measures hybrid search quality across curated benchmark fixtures (Recall@5: `0.6667`, Precision@5: `0.3817`, MRR: `0.6333`, Context-Assertion Overlap: `0.6673`).
- **Local Framework Processing Characterization**: In-process runtime latency profiles ($N=30$ iterations) measuring orchestration overhead (~47ms), hybrid RAG (~2.2ms), semantic memory search (~6.5ms), and AST calculator execution (~0.013ms). *Excludes real LLM/network inference; P99 represents an approximate upper-tail observation, not a production SLO.*
- **Run-Scoped Tool Failure Isolation**: Deterministically verifies execution limits (10 permitted calls, 11th blocked) and consecutive-failure tool disablement (3 errors disable tool; success resets streak).
- **Deterministic Cross-Scope Memory Isolation Verification**: Verifies zero cross-scope data leakage ($0.0\%$ leakage rate across tested isolation scenarios) under Chroma metadata segregation.
- **Versioned Token-Cost Projection**: Deterministic token expenditure projections using the versioned pricing registry (`MODEL_PRICING_REGISTRY`) under representative canonical workload assumptions.

```bash
# Execute Phase H benchmark suite; machine-specific results are written under benchmarks/results/local/
python -m benchmarks.runners.benchmark_runner --all
```

*Detailed methodology, statistical interpretations, and claim boundaries are documented in [docs/development/benchmarks.md](docs/development/benchmarks.md) and [docs/operations/performance-benchmarking.md](docs/operations/performance-benchmarking.md) (Phase H latency, concurrency, RAG scaling, and capacity analysis).*

---

## 🐳 Deployment & Operations

### Container Architecture
The full-stack platform is containerized via `docker-compose.yml` (`frontend`, `backend`, `postgres`, `redis`) and hardened for production via `docker-compose.prod.yml`:
- **Frontend Studio (`frontend/Dockerfile`)**: Node 24-slim multi-stage standalone Next.js build (`UID/GID 10001`), exposing `3000` and proxying all API calls through its same-origin BFF to `http://backend:8000` over `orchestrator_net`.
- **Backend API (`Dockerfile`)**: Python 3.12-slim non-root container (`UID/GID 10001`) with pre-warmed ONNX `all-MiniLM-L6-v2` cache and `/app/data/chroma` + `/app/data/chroma_memory` backed by named volume `chroma_data`.
- **PostgreSQL 16 & Redis 7**: Persistent `postgres_data` and `redis_data` volumes bound to `127.0.0.1` in development and isolated inside `orchestrator_net` (`ports: !reset []`) in production alongside `backend`.

### Full-Stack Docker Compose (Windows PowerShell)
1. **Prerequisites**: Docker Desktop (Linux containers + Compose v2), `.env` copied from `.env.example` (set `LLM_PROVIDER="openrouter"`, `OPENROUTER_API_KEY`, and for local container testing `AUTH_MODE="dev"`, `AUTH_DEV_BYPASS_ENABLED=true`, `NEXT_PUBLIC_STUDIO_AUTH_HINT="dev"`). Never commit `.env` or bake secrets into images.
2. **Start full stack**:
   ```powershell
   docker compose up -d --build
   ```
3. **Endpoints**:
   - **Frontend Studio UI**: `http://127.0.0.1:3000`
   - **Backend Liveness / Readiness**: `http://127.0.0.1:8000/health` and `http://127.0.0.1:8000/api/v1/health`
4. **Logs, restart & stop**:
   ```powershell
   docker compose logs -f frontend backend
   docker compose restart frontend backend
   docker compose down        # preserves postgres_data, redis_data, and chroma_data
   ```
5. **Production overlay**: Requires strong runtime `POSTGRES_PASSWORD`, `CORS_ORIGINS`, `STUDIO_ALLOWED_ORIGINS`, `AUTH_MODE="jwt"` (`JWT_SECRET_KEY` ≥ 32 chars or `JWT_PUBLIC_KEY`) or `AUTH_MODE="oidc"` (`OIDC_ISSUER` + `OIDC_AUDIENCE`), `AUTH_DEV_BYPASS_ENABLED=false`, and real LLM/embedding credentials (`docker compose -f docker-compose.yml -f docker-compose.prod.yml up -d --build`). Cloud deployment (e.g., Azure Container Apps / AKS, TLS termination, external IdP) is **not** provisioned here.

### Deployment Verification Script
To verify an active deployment end-to-end:
```bash
python scripts/verify_deployment.py --base-url http://127.0.0.1:8000
```
This script exercises:
1. Liveness (`GET /health`)
2. Readiness (`GET /api/v1/health`)
3. RAG Ingestion & Query
4. Semantic Memory Storage & Search
5. Multi-Agent Orchestration Execution

*Detailed operational guidelines and honest verification boundaries are documented in [docs/operations/deployment.md](docs/operations/deployment.md).*

---

## ⚠️ Known Limitations & External Prerequisites

To ensure complete engineering transparency:

1. **External Infrastructure & Environment Prerequisites**: Live Docker runtime, named-volume restart persistence, PostgreSQL 16 (`15432`), Redis 7 (`16379`), cross-process Uvicorn revocation/rate limiting, and Python `3.12.16` container test execution (`402` offline + `4` live tests) passed in Phase L. Remaining external deployment prerequisites are external cloud OIDC IdP / BFF integration (`OVR-04`), cloud ALB/API Gateway/WAF edge throttling (`OVR-06`), external OTLP collector export (`OVR-07` — not implemented), live paid LLM API keys (`OVR-09`), and host Windows WDAC exception / Linux benchmark re-run under Python `3.12` (`OVR-10`). See [outstanding-verification-register.md](docs/operations/outstanding-verification-register.md).
2. **Telemetry Scope**: `TELEMETRY_EXPORTER` supports `memory | console | none`; external OTLP collector export (`OVR-07`) is not implemented.
3. **LLM Evaluation Judge**: The automated evaluation framework includes heuristic metrics and an optional LLM-as-a-judge component; the judge is invoked on-demand and is not run on live user traffic.
4. **Token Cost Modeling**: Token cost estimates are calculated from versioned pricing tables and rely on provider token reporting accuracy; mock providers do not fabricate token counts.
5. **Redis Role**: Redis 7 backs distributed JWT revocation and tiered rate limiting (`RedisSecurityStore` when `SECURITY_STORAGE_BACKEND=auto|redis`), while `/api/v1/health` reports `"redis": "non_critical"` for core app boot/readiness compatibility.
6. **Authentication & Security Scope**: Fail-closed JWT/OIDC authentication, `Admin`/`Operator` RBAC, tenant/owner resource isolation, SHA-256 `jti` revocation (`POST /api/v1/auth/revoke`), and trusted-proxy tiered API rate limiting (`429`/`503`) are implemented and live-verified against Redis 7 & PostgreSQL 16; external IdP and edge WAF remain external prerequisites.
7. **Web Frontend Scope**: The `frontend/` workspace provides the Next.js App Router Studio UI and same-origin BFF proxy (`/`, `/approvals`, `/knowledge`, `/capabilities`, `/telemetry`) backed by the FastAPI REST API (offline-first with live provider compatibility; no separate SSE/WebSocket streaming channel).
8. **Replay Determinism**: When replaying threads with live external LLMs, completions are subject to model nondeterminism unless inputs and tool results are explicitly mocked.
9. **Security Scope**: Structural guardrails (SSRF DNS pinning & IP filters, AST calculators, call budgets, payload caps) contain execution blasts but do not provide semantic prompt-injection classification.

---

## 🔒 Project Closure & Maintenance Scope

The engineering roadmap is **formally closed** following Phase M final acceptance verification:

- **Final Acceptance Decision:** See [Final Project Acceptance Report](docs/operations/final-project-acceptance-report.md).
- **Post-Closure Maintenance Record:** Non-blocking enhancements and external deployment items are tracked in [Maintenance Backlog](docs/operations/maintenance-backlog.md) (no active feature phases remain).

---

## 📚 Complete Documentation Index

For detailed guides, please explore the `docs/` package:

- [Final Project Acceptance Report (Phase M)](docs/operations/final-project-acceptance-report.md)
- [Post-Closure Maintenance Backlog](docs/operations/maintenance-backlog.md)
- [Outstanding Verification Register (Phases B–M)](docs/operations/outstanding-verification-register.md)
- [System Architecture (Reconstructed from Code)](docs/architecture/system-architecture.md)
- [System Architecture Overview](docs/architecture/overview.md)
- [Runtime Execution Flow & Alternate Branches](docs/architecture/runtime-flow.md)
- [Component & Subsystem Map](docs/architecture/component-map.md)
- [Architecture & Sequence Diagrams](docs/architecture/diagrams.md)
- [REST API Reference (Authoritative)](docs/api/api-reference.md)
- [REST API Overview](docs/api/overview.md)
- [Local Development Setup](docs/development/setup.md)
- [Configuration Reference](docs/development/configuration.md)
- [Testing Strategy & Verification](docs/development/testing.md)
- [Platform Benchmarks & Engineering Evidence](docs/development/benchmarks.md)
- [Performance Benchmarking & Capacity Analysis](docs/operations/performance-benchmarking.md)
- [Canonical Demo & Walkthrough Guide](docs/development/canonical-demo.md)
- [Deployment & Infrastructure Operations](docs/operations/deployment.md)
- [Health & Self-Healing Readiness Probes](docs/operations/health-and-readiness.md)
- [Phase I–L Infrastructure & Security Verification Reports](docs/operations/phase-l-infrastructure-integration-report.md)
- [Operational Troubleshooting Guide](docs/operations/troubleshooting.md)
- [Platform Security Model](docs/security/security-model.md)
- [Security Review & Threat Architecture](docs/security/security-review.md)
- [Architectural Decision Records (ADRs 001–005)](docs/decisions/)
