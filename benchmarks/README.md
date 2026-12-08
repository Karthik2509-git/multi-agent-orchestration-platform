# Benchmarks

This directory houses two complementary benchmarking systems:

1. **Phase 8 Deterministic Evaluation & Invariants (`scripts/run_benchmarks.py`):**
   Produces retrieval metrics (`Recall@5`, `Precision@5`, `MRR`, `Context-Assertion Overlap`), run-scoped tool guardrails, cross-scope memory isolation, and versioned token-cost projections. Reference fixture: [`benchmarks/results/benchmark_report.json`](results/benchmark_report.json). See [`docs/development/benchmarks.md`](../docs/development/benchmarks.md).

2. **Phase H Performance Benchmarking & Capacity Analysis (`benchmarks/`):**
   Comprehensive performance, concurrency, latency-breakdown, and regression framework covering individual agents, all 5 LangGraph workflows, native/MCP/SSRF tools, ChromaDB RAG scaling + optional local ONNX probe, authenticated FastAPI load testing, and failure/timeout/cancellation behavior.

## Quick Commands (Windows PowerShell)

```powershell
# Run the full offline Phase H suite and generate JSON, CSV, Markdown, and SVG charts
.venv\Scripts\python.exe -m benchmarks.runners.benchmark_runner --all --report

# Compare current run against saved Phase H baseline (benchmarks/results/phase_h_baseline.json)
.venv\Scripts\python.exe -m benchmarks.runners.benchmark_runner --all --compare-baseline

# Run concurrent API load test against in-process FastAPI (or --base-url for live server)
.venv\Scripts\python.exe -m benchmarks.runners.load_runner --concurrency 1,5,10,25 --requests 50
```

See [`docs/operations/performance-benchmarking.md`](../docs/operations/performance-benchmarking.md) for methodology, baseline metrics, bottleneck analysis, and safety guards (`--allow-real-provider`). Local machine-specific run folders under `benchmarks/results/local/` are ignored by Git.
