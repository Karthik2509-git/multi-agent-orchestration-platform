# Performance Benchmarking & Capacity Analysis Guide

This guide documents the Phase H performance benchmarking framework in `benchmarks/`, how to reproduce runs safely, how to interpret metrics and regression gates, and the measured bottlenecks and capacity findings observed on the current codebase.

---

## 1. Methodology & Measurement Scope

The platform is benchmarked along two distinct dimensions:

1. **Offline Platform Overhead (`MockLLMProvider`, default):** Measures FastAPI request lifecycle, JWT authentication/RBAC, LangGraph state transitions, Supervisor routing decisions, AST/SSRF/guardrail validation, ChromaDB persistence, hybrid BM25+RRF retrieval, in-process MCP tool calls, and timeout/cancellation handling—without network variance or paid API costs.
2. **External Provider / Infrastructure Latency (strictly opt-in):** When explicitly enabled via configuration **and** `--allow-real-provider`, real LLM providers (`openrouter`, `gemini`, `groq`, `openai`) can be benchmarked with `provider_latency_ms` separated from total application latency.

> **Important Honesty Rule:** Mock benchmarks do **not** simulate remote LLM token generation latency or remote Postgres network round-trips. Token counts (`token_usage`) are recorded only when returned directly by the active provider and are never fabricated. Small-sample tail percentiles (`N < 100`) are explicitly flagged with a `caveat`.

---

## 2. Benchmark Architecture

```text
benchmarks/
├── config/
│   ├── benchmark_config.yaml   # Offline-first defaults, RAG sizes, concurrency, regression thresholds
│   └── loader.py               # YAML loader & strict opt-in real-provider validator
├── reporting/
│   ├── metrics.py              # LatencyStats, ctypes/proc RSS+CPU sampler, JSON/CSV, baseline diffing
│   ├── visualization.py        # Dependency-free self-contained SVG chart generator
│   └── report_generator.py     # Markdown performance summary & bottleneck analysis
├── runners/
│   ├── benchmark_runner.py     # Unified CLI orchestrator (--all, --scenario, baseline management)
│   └── load_runner.py          # Concurrent HTTP load CLI (--concurrency, --requests, --base-url)
├── scenarios/
│   ├── common.py               # InstrumentedLLMProvider, isolated test Settings & JWT minting
│   ├── agent_execution.py      # Individual timing: Supervisor, Research, Data, Code, Final, ToolCallingAgent
│   ├── orchestration.py        # 5 LangGraph workflows + per-node stream timings + overhead vs baseline
│   ├── tool_execution.py       # Calculator, KnowledgeSearch, SafeHTTPGet (local test server + SSRF check), MCP
│   ├── rag_retrieval.py        # Isolated Chroma ingest/semantic/hybrid RRF scaling + optional local ONNX probe
│   ├── concurrent_requests.py  # Authenticated FastAPI ASGI / external HTTP load over concurrency ladder
│   └── failure_recovery.py     # Slow LLM, LLM/tool timeouts, guardrails, MCP down, RAG error, cancellation
└── results/
    ├── benchmark_report.json   # Phase 8 reference deterministic report (scripts/run_benchmarks.py)
    ├── phase_h_baseline.json   # Phase H reproducible baseline for regression comparison
    └── local/<run_id>/         # Timestamped local runs (results.json, results.csv, summary.md, charts/*.svg)
```

---

## 3. Running Benchmarks (Windows PowerShell)

All commands below assume an activated or local `.venv` in the repository root and run 100% offline:

### Run the full Phase H suite

```powershell
.venv\Scripts\python.exe -m benchmarks.runners.benchmark_runner --all --report
```

### Run individual scenarios

```powershell
.venv\Scripts\python.exe -m benchmarks.runners.benchmark_runner --scenario agents --scenario orchestration --iterations 20
.venv\Scripts\python.exe -m benchmarks.runners.benchmark_runner --scenario tools --iterations 20
.venv\Scripts\python.exe -m benchmarks.runners.benchmark_runner --scenario rag --rag-sizes 100,500
.venv\Scripts\python.exe -m benchmarks.runners.benchmark_runner --scenario concurrent
.venv\Scripts\python.exe -m benchmarks.runners.benchmark_runner --scenario failure
```

### Run concurrent API load tests

```powershell
# In-process authenticated FastAPI ASGI load test (MockLLM)
.venv\Scripts\python.exe -m benchmarks.runners.load_runner --concurrency 1,5,10,25 --requests 50

# Target an external running server instance (e.g. Docker / Uvicorn)
.venv\Scripts\python.exe -m benchmarks.runners.load_runner --base-url http://127.0.0.1:8000 --auth-token "<JWT>" --concurrency 5 --requests 50
```

### Regression baseline management

Baselines are **never** overwritten automatically. Save or compare explicitly:

```powershell
# Explicitly update the saved regression baseline
.venv\Scripts\python.exe -m benchmarks.runners.benchmark_runner --all --save-baseline

# Compare current performance against baseline (flags >15% p50, >20% p95, >15% throughput drop, +0.02 error)
.venv\Scripts\python.exe -m benchmarks.runners.benchmark_runner --all --compare-baseline

# Fail CLI exit code (exit 2) when regressions exceed thresholds (suitable for CI perf gates)
.venv\Scripts\python.exe -m benchmarks.runners.benchmark_runner --scenario agents --scenario orchestration --compare-baseline --fail-on-regression
```

### Run Phase H pytest verification

```powershell
.venv\Scripts\python.exe -m pytest -m benchmark -v
```

---

## 4. Measured Baseline Results (`MockLLMProvider`)

**Reference Run:** `run-20261126T102033Z-de6615` (`feature/final-verification-deployment-readiness` @ `d30aae1`, Windows 11, Python 3.14.3, 16 logical CPUs, 15.6 GB RAM, `MockLLMProvider` + `MockEmbeddingProvider` unless noted). Follow-up concurrency verification: `run-20261126T102455Z-5ad856` (`N=50`, `c=5`). All cases achieved **0.0% error rate**.

### A. Individual Agents (`N=15`)

| Case | p50 (ms) | p95 (ms) | Mean (ms) | Throughput (req/s) |
|---|---:|---:|---:|---:|
| `supervisor_routing` | 0.11 | 0.40 | 0.16 | 6107.2 |
| `research_agent` | 0.08 | 0.12 | 0.09 | 11506.6 |
| `code_agent` | 0.07 | 0.32 | 0.12 | 8025.3 |
| `final_agent` | 0.08 | 0.18 | 0.10 | 10132.4 |
| `data_agent_with_calculator` | 0.35 | 1.27 | 0.54 | 1853.2 |
| `tool_calling_agent` (single-agent loop + calc) | 0.54 | 2.25 | 0.85 | 1170.4 |

### B. End-to-End Orchestration & Node Breakdown (`N=15`, `MemorySaver`)

| Workflow | Route / Scope | p50 (ms) | p95 (ms) | Framework Overhead vs Single Agent | Dominant Mean Nodes |
|---|---|---:|---:|---:|---|
| `workflow_1_research` | Supervisor → Research → Final | 40.14 | 75.84 | +40.02 ms | `supervisor` (27.18 ms), `research` (6.60 ms), `final` (6.36 ms) |
| `workflow_2_data_calculator` | Supervisor → Data → Calculator → Final | 47.56 | 140.73 | +47.45 ms | `supervisor` (28.77 ms), `data` (18.83 ms), `final` (7.89 ms) |
| `workflow_3_code_mcp` | Supervisor → Code → `mcp.local.calculator` → Final | 40.54 | 58.39 | +40.43 ms | `supervisor` (20.26 ms), `code` (12.87 ms) |
| `workflow_4_research_rag` | Supervisor → Research → `knowledge_search` → Final | 54.88 | 74.30 | +54.76 ms | `research` (30.46 ms incl. Chroma), `supervisor` (17.76 ms) |
| `workflow_5_multi_specialist` | Supervisor → Research → Data → Code → Final | 89.36 | 139.26 | +89.24 ms | `supervisor` (50.43 ms across 4 hops), `data` (17.15 ms) |

### C. Individual Tool Execution (`N=15`)

| Tool / Guardrail | Mode | p50 (ms) | p95 (ms) | Mean (ms) |
|---|---|---:|---:|---:|
| `http_get_ssrf_blocked` | Production SSRF loopback validation (`127.0.0.1` rejected) | 4.37 | 7.69 | 5.06 |
| `guardrail_oversized_rejection` | Input size ceiling validation | 4.92 | 6.39 | 4.80 |
| `mcp_local_calculator` | In-process MCP stdio/memory adapter | 6.55 | 13.42 | 7.73 |
| `calculator` | Guarded AST Python evaluator | 7.21 | 33.21 | 12.63 |
| `mcp_local_text_stats` | In-process MCP stdio/memory adapter | 7.37 | 12.79 | 8.17 |
| `knowledge_search` | Hybrid RAG over 50-doc disk ChromaDB | 32.34 | 82.20 | 41.01 |
| `http_get_local_server` | `SafeHTTPGetTool` → local HTTP test server (per-call `AsyncClient`) | 1432.06 | 1674.05 | 1472.06 |

### D. RAG Ingestion & Retrieval Scaling (`ChromaVectorStore` + `MockEmbeddingProvider`)

| Operation | Dataset Size | p50 (ms) | p95 (ms) | Mean (ms) | Notes |
|---|---:|---:|---:|---:|---|
| `ingest_100_docs` | 100 | 57.29/doc | — | 57.29/doc | Total: 5.73 s |
| `ingest_500_docs` | 500 | 72.19/doc | — | 72.19/doc | Total: 36.10 s |
| `ingest_1000_docs` | 1000 | 87.56/doc | — | 87.56/doc | Total: 87.56 s |
| `cold_query_100_top5` | 100 | 54.29 | 54.29 | 54.29 | First hybrid query (~1.7x warm) |
| `semantic_100_top5` | 100 | 13.42 | 15.21 | 13.29 | Near-constant HNSW scaling |
| `semantic_500_top5` | 500 | 17.32 | 31.38 | 20.54 | Near-constant HNSW scaling |
| `semantic_1000_top5` | 1000 | 12.19 | 13.70 | 12.17 | Near-constant HNSW scaling |
| `hybrid_rrf_100_top5` | 100 | 31.86 | 37.14 | 32.83 | Chroma + BM25 + RRF |
| `hybrid_rrf_500_top5` | 500 | 95.94 | 310.34 | 135.09 | Scales ~linearly with corpus |
| `hybrid_rrf_1000_top3` | 1000 | 219.22 | 445.64 | 267.17 | — |
| `hybrid_rrf_1000_top5` | 1000 | 183.24 | 343.40 | 214.24 | — |
| `hybrid_rrf_1000_top10` | 1000 | 236.31 | 397.13 | 269.66 | — |
| `local_onnx_embed_query` | — | 2221.44 | 3356.82 | 2414.82 | Cached `all-MiniLM-L6-v2` ONNX (`N=5`, CPU) |

### E. Concurrent API Load (`POST /api/v1/orchestration/run`, JWT + Disk Chroma Memory, ASGI)

| Concurrency | Total Requests | p50 (ms) | p95 (ms) | Mean (ms) | Throughput (req/s) | Error % | RSS (MB) |
|---:|---:|---:|---:|---:|---:|---:|---:|
| 1 | 25 | 113.33 | 363.40 | 148.21 | 6.74 | 0.0% | 272.2 |
| 5 | 25 | 700.09 | 935.08 | 715.90 | 6.68 | 0.0% | 272.7 |
| 5 (`load_runner`) | 50 | 602.58 | 954.89 | 655.04 | 7.51 | 0.0% | 225.1 |
| 10 | 25 | 1232.15 | 1336.50 | 1122.97 | 8.11 | 0.0% | 274.5 |
| 25 | 25 | 2812.60 | 2840.64 | 2815.80 | 8.73 | 0.0% | 280.8 |

### F. Failure, Timeout & Cancellation Behavior (`N=5`, `timeout=40 ms`, `slow_delay=120 ms`)

| Scenario | p50 (ms) | p95 (ms) | Success Criteria |
|---|---:|---:|---|
| `slow_llm_graceful_completion` | 380.20 | 648.30 | Completed cleanly with `provider_p50=125.46 ms` |
| `llm_timeout_detection` | 47.19 | 50.39 | Detected `asyncio.TimeoutError` within ~7 ms of deadline |
| `tool_timeout_enforcement` | 46.80 | 47.66 | `ToolRegistry` aborted slow tool cleanly (`timed out`) |
| `tool_guardrail_rejection` | 0.50 | 0.72 | Rejected oversized input before execution |
| `mcp_unavailable_failure` | 0.55 | 0.81 | Returned structured tool failure on unreachable MCP server |
| `rag_retrieval_failure_propagation` | 0.07 | 0.15 | Propagated retrieval failure cleanly without hanging |
| `orchestration_cancellation_propagation` | 86.68 | 94.06 | Propagated `CancelledError` & cleared `execution_id` context |

---

## 5. Bottleneck Analysis & Production Capacity Implications

### Observed Primary Bottlenecks

1. **Synchronous ChromaDB / SQLite Memory & Retrieval Serialization under Concurrency:**
   Under concurrent `POST /api/v1/orchestration/run` calls, single-process throughput saturates around **~7–9 req/s** while median latency grows roughly linearly (`113 ms` at `c=1` → `2813 ms` at `c=25`). Each request executes `memory_retrieval_node` and `memory_storage_node` against local persistent ChromaDB/SQLite inside the Python process, creating SQLite write contention and event-loop serialization.
2. **Hybrid BM25 Index Reconstruction per Query:**
   While pure vector search (`semantic_*`) remains flat at `12–17 ms` from `100` to `1000` docs (HNSW indexing), `hybrid_rrf` latency scales linearly (`31.9 ms` → `95.9 ms` → `183.2 ms`) because `HybridRetriever` fetches stored documents and rebuilds the BM25 corpus per search call.
3. **Single-Document Sequential RAG Ingestion:**
   Individual document writes increase from `57.3 ms/doc` (`100` docs) to `87.6 ms/doc` (`1000` docs) due to repeated single-chunk SQLite transactions and HNSW incremental persistence.
4. **LangGraph Hop & Supervisor Overhead vs Single Agent:**
   A single `ToolCallingAgent` takes `0.54 ms` (MockLLM), whereas LangGraph multi-agent orchestration takes `40.1 ms` (`workflow_1`) to `89.4 ms` (`workflow_5`) due to graph dispatch, `MemorySaver` state cloning, OpenTelemetry span creation, and sequential Supervisor calls (`supervisor` node consumes ~55–68% of non-RAG workflow time).
5. **Local CPU ONNX Embedding & Per-Call HTTP Client Creation:**
   Cached `all-MiniLM-L6-v2` ONNX inference took `2.22 s` p50 for cold/small-batch CPU embedding vs `<0.1 ms` mock embeddings, and `SafeHTTPGetTool` instantiating a fresh `httpx.AsyncClient` per request averaged `1.43 s` on Windows loopback tests.
6. **Memory Telemetry Under Concurrency:**
   In-process RSS remained bounded around `203 MB → 281 MB` across all tests (~`+78 MB` total growth across Chroma collections, LangGraph state, and 25 concurrent requests). Note: under burst in-process concurrency with `memory` OTel exporter, `Telemetry span export failed safely: TypeError` warnings were logged gracefully without impacting request success (`0%` error rate).

### Realistic Infrastructure Capacity & Recommendations

- **Single Worker Capacity:** With local file-backed ChromaDB memory enabled and `MockLLMProvider`, one Python async worker sustains **~7–9 orchestration req/s** before p95 exceeds `1 s`. In real deployments using external LLMs (`0.5–3 s` per LLM call × 2–8 calls), external LLM inference latency will dominate single-request wall-clock duration, while local Chroma/memory blocking limits concurrent connection capacity per worker.
- **High-ROI Non-Architectural Optimizations (for future phases):**
  1. Offload synchronous `ChromaVectorStore` / `ChromaMemoryStore` / ONNX operations to a bounded worker threadpool (`asyncio.to_thread`) and use PostgreSQL `AsyncPostgresSaver` in production instead of local SQLite Chroma writes in the hot path.
  2. Cache/maintain incremental BM25 inverted indices across queries instead of scanning all documents per `hybrid` retrieval.
  3. Support batch document ingestion in `RAGService` so chunks commit in larger vector-store batches.
  4. Warm-initialize `LocalEmbeddingProvider` ONNX weights during container startup and configure multi-worker Uvicorn / ECS horizontal autoscaling behind an ALB.

---

## 6. Verification Gaps on Current Host

- **PostgreSQL 16 Checkpointer Benchmarks:** Not executed live because PostgreSQL (`127.0.0.1:5432`) was offline on the local Windows host (`MemorySaver` was used).
- **Docker Container Resource & Multi-Container Benchmarks:** Not executed live because the Docker Desktop daemon (`//./pipe/dockerDesktopLinuxEngine`) was offline on the local host.
- **Live Paid LLM API Latency:** Intentionally not invoked by default to avoid unauthorized spend; supported strictly via `--provider <name> --allow-real-provider`.
