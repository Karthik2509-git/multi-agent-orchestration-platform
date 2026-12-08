# Architecture Diagrams

All diagrams below are derived directly from the implemented codebase (`src/app/`, `Dockerfile`, `docker-compose.yml`, and `docker-compose.prod.yml`).

---

## 1. High-Level System Architecture

```mermaid
flowchart TB
    Client["Client / Future Next.js BFF"] -->|"HTTP + Bearer JWT or HTTPOnly Cookie"| FastAPI["FastAPI App (src/app/main.py)"]

    subgraph CoreAPI["API & Security Layer"]
        FastAPI --> Corr["Correlation Middleware (X-Execution-ID / X-Trace-ID)"]
        Corr --> Auth["Auth & RBAC (JWT / OIDC+JWKS / OwnershipService)"]
        Auth --> Routes["API v1 Routers (/health, /api/v1/*)"]
    end

    subgraph Runtime["Orchestration & Domain Services"]
        Routes --> AgentSvc["AgentService (ToolCallingAgent)"]
        Routes --> OrchSvc["OrchestrationService (LangGraph)"]
        Routes --> HITLSvc["HITLService & ReplayService"]
        Routes --> RAGSvc["RAGService"]
        Routes --> MemSvc["MemoryService"]
        Routes --> MCPSvc["MCPService"]
    end

    subgraph Stores["Persistence & External Integrations"]
        OrchSvc & HITLSvc -->|"CHECKPOINT_BACKEND=postgres|memory"| PG["PostgreSQL 16 (Checkpoints + resource_ownership)"]
        RAGSvc --> ChromaRAG["ChromaDB VectorStore (./data/chroma)"]
        MemSvc --> ChromaMem["ChromaDB MemoryStore (./data/chroma_memory)"]
        MCPSvc --> LocalMCP["In-Process FastMCP Server (local)"]
        AgentSvc & OrchSvc --> LLM["LLMFactory (Mock | OpenRouter | Gemini | Groq | OpenAI)"]
        Redis["Redis 7 (Compose provisioned; non_critical, no runtime r/w)"]
    end
```

---

## 2. Multi-Agent Orchestration Flow

```mermaid
flowchart TD
    Start(["POST /api/v1/orchestration/run"]) --> MemRet["memory_retrieval_node"]
    MemRet --> Sup["supervisor_node (SupervisorAgent)"]

    Sup -->|"next_agent = research"| Res["research_node (ResearchAgent + Registry Tools)"]
    Sup -->|"next_agent = data"| Data["data_node (DataAgent + Calculator/Tools)"]
    Sup -->|"next_agent = code"| Code["code_node (CodeAgent + Registry Tools, No Shell Exec)"]
    Sup -->|"next_agent = final or step >= 8"| AG["approval_gate_node (EscalationPolicy)"]

    Res & Data & Code --> Sup

    AG -->|"HITL triggered"| Interrupt(["LangGraph interrupt() -> status=interrupted"])
    AG -->|"Approved / No HITL"| Final["final_node (FinalAgent)"]
    Final --> MemStore["memory_storage_node"]
    MemStore --> EndNode(["OrchestrationRunResponse"])
```

---

## 3. Tool Execution and MCP Integration

```mermaid
flowchart LR
    Agent["Agent (ToolCalling / Research / Data / Code)"] -->|"execute(name, args, ToolExecutionContext)"| Reg["ToolRegistry"]

    Reg --> Perm{"Permission Check<br/>(mcp:execute / tool:sensitive)"}
    Perm -->|"Denied"| ErrPerm["ToolResult(success=False, authorization_error)"]
    Perm -->|"Allowed"| Budget{"Run Budget &<br/>Circuit Breaker OK?"}
    Budget -->|"Exceeded/Disabled"| ErrBud["ToolResult(success=False)"]
    Budget -->|"OK"| Guard["ToolGuardrails (Schema + Input Size <= 64KB)"]

    Guard --> Timeout["asyncio.wait_for(tool_execution_timeout)"]
    Timeout --> Calc["CalculatorTool (AST)"]
    Timeout --> HTTP["SafeHTTPGetTool (Allowlist + DNS Pin + SSRF IP Check)"]
    Timeout --> KS["KnowledgeSearchTool (RAGService + Tenant/Owner Filter)"]
    Timeout --> MCPAdapt["MCPToolAdapter (mcp.local.*)"]

    MCPAdapt --> MCPClient["MCPClient"] --> LocalSrv["Local MCPServer (calculator, text_stats)"]
```

---

## 4. Authentication and Authorization Flow

```mermaid
sequenceDiagram
    autonumber
    participant C as Caller / BFF
    participant API as FastAPI Endpoint
    participant Auth as AuthProvider (jwt | oidc | dev)
    participant IdP as OIDC / JWKS Endpoint (when AUTH_MODE=oidc)
    participant RBAC as require_permission + OwnershipService

    C->>API: Request + Authorization Bearer or Cookie
    API->>Auth: Extract & validate token (reject alg=none)
    alt AUTH_MODE = oidc
        Auth->>IdP: GET /.well-known/openid-configuration & /jwks.json (TTL cached)
        IdP-->>Auth: Public JWKS keys
    end
    Auth-->>API: Verified AuthenticatedUser (or 401 Unauthorized)
    API->>RBAC: Check Permission & resource owner_id / tenant_id
    alt Missing Permission or Foreign Resource
        RBAC-->>C: 403 Forbidden (or 404 on filtered store lookup)
    else Authorized
        RBAC-->>API: Proceed to domain service
    end
```

---

## 5. Knowledge Ingestion and Retrieval

```mermaid
flowchart LR
    Upload["POST /documents or /documents/upload"] --> Stream["Bounded Stream Read (64KB chunks <= RAG_MAX_FILE_SIZE_BYTES)"]
    Stream --> Val["Filename Sanitize + Format (.txt/.md/.pdf) + %PDF Check"]
    Val --> Chunk["RecursiveChunker (size=800, overlap=150)"]
    Chunk --> EmbIngest["EmbeddingProvider (local ONNX | mock | openai)"]
    EmbIngest --> Store["ChromaVectorStore (owner_id, tenant_id metadata)"]

    Query["POST /search or /query"] --> Scope["Tenant/Owner Metadata Filter"]
    Scope --> Dense["Dense Vector Search (Chroma)"]
    Scope --> BM25["BM25 Lexical Score (rebuilt over stored chunks)"]
    Dense & BM25 --> RRF["Reciprocal Rank Fusion (alpha=0.6)"]
    RRF --> TopK["Top-K Results / Grounded Citations"]
```

---

## 6. HITL and Replay Workflow

```mermaid
sequenceDiagram
    autonumber
    participant Op as Operator / Admin
    participant API as HITL & Replay Endpoints
    participant Own as OwnershipService
    participant CP as Checkpointer (Postgres / Memory)
    participant Graph as LangGraph Orchestration

    Op->>API: GET /api/v1/hitl/pending/{thread_id}
    API->>Own: Verify thread owner_id / tenant_id
    API->>CP: Inspect interrupt payload
    API-->>Op: PendingApprovalResponse

    Op->>API: POST /api/v1/hitl/resume/{thread_id} (decision, interrupt_id)
    API->>CP: Verify thread exists (404) & pending interrupt matches (409)
    API->>Graph: ainvoke(Command(resume=...), thread_id)
    Graph-->>Op: ResumeTaskResponse (completed | interrupted | error)

    Op->>API: POST /api/v1/orchestration/replay (Admin + source_thread_id)
    API->>Own: Verify source thread ownership
    API->>CP: Fork snapshot + apply validated state modifications
    API->>Graph: Execute new replay_thread_id
    API-->>Op: ReplayResult
```

---

## 7. Infrastructure and Persistence Architecture

```mermaid
flowchart TB
    subgraph Compose["Docker Compose Network (orchestrator_net)"]
        Backend["backend (python:3.12-slim, UID 10001, :8000)"]
        PG["postgres (postgres:16-alpine, 127.0.0.1:5432 dev / internal prod)"]
        Redis["redis (redis:7-alpine, 127.0.0.1:6379 dev / internal prod)"]
    end

    VolChroma[("chroma_data:/app/data")] --- Backend
    VolPG[("postgres_data:/var/lib/postgresql/data")] --- PG
    VolRedis[("redis_data:/data")] --- Redis

    Backend -->|"psycopg AsyncConnectionPool (checkpoints + ownership)"| PG
    Backend -.->|"Not used at runtime (non_critical readiness)"| Redis
    Probe["Orchestrator Probe"] -->|"GET /health (liveness)"| Backend
    Probe -->|"GET /api/v1/health (readiness)"| Backend
```
