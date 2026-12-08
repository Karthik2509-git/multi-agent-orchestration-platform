"""Scenario D: RAG ingestion, vector/BM25/hybrid RRF retrieval scaling benchmarks."""

from __future__ import annotations

import asyncio
import tempfile
import time
from pathlib import Path
from typing import List

from benchmarks.config.loader import BenchmarkConfig
from benchmarks.reporting.metrics import (
    ProcessTelemetrySampler,
    ScenarioBenchmarkRecord,
    compute_latency_stats,
)
from benchmarks.scenarios.common import (
    build_benchmark_settings,
    release_chroma_handles,
    run_timed_case,
)
from src.app.rag.chroma_store import ChromaVectorStore
from src.app.rag.embeddings import LocalEmbeddingProvider, MockEmbeddingProvider
from src.app.rag.service import RAGService

_TOPICS = [
    "LangGraph checkpointing with PostgreSQL and in-memory fallback",
    "Hybrid RAG retrieval combining dense embeddings with BM25 and Reciprocal Rank Fusion",
    "MCP stdio and local server adapter tool schema discovery",
    "OpenTelemetry distributed trace spans and Prometheus cardinality discipline",
    "SSRF DNS pinning and strict domain allowlist controls for HTTP tools",
    "Human-in-the-loop confidence escalation thresholds and reviewer approvals",
    "FastAPI async worker concurrency and JWT RBAC resource ownership verification",
    "ChromaDB collection isolation and recursive document chunk overlap tuning",
]


def _synthetic_document(idx: int) -> str:
    topic = _TOPICS[idx % len(_TOPICS)]
    return (
        f"Benchmark Document #{idx}. Primary Topic: {topic}. "
        f"Details: Section {idx % 12} discusses latency p50/p95, throughput capacity, "
        f"bounded memory growth, and deterministic verification tag doc-{idx}."
    )


async def run_rag_retrieval_benchmarks(config: BenchmarkConfig) -> List[ScenarioBenchmarkRecord]:
    """Benchmark RAG ingestion, semantic vs hybrid RRF scaling, top_k, cold/warm, and ONNX."""
    records: List[ScenarioBenchmarkRecord] = []
    queries = [
        "hybrid retrieval BM25 Reciprocal Rank Fusion",
        "LangGraph PostgreSQL checkpointing persistence",
        "OpenTelemetry distributed trace cardinality",
        "SSRF DNS pinning allowlist HTTP",
        "JWT RBAC resource ownership authorization",
    ]
    sizes = sorted(set(config.rag.dataset_sizes))
    q_iterations = config.rag.queries_per_size

    for size in sizes:
        with tempfile.TemporaryDirectory(
            prefix=f"phase_h_rag_{size}_", ignore_cleanup_errors=True
        ) as tmp:
            tmp_path = Path(tmp)
            settings = build_benchmark_settings(tmp_path, mcp_enabled=False)
            embedder = (
                LocalEmbeddingProvider()
                if config.embedding_provider == "local"
                else MockEmbeddingProvider(dimension=64)
            )
            store = ChromaVectorStore(
                collection_name=f"bench_rag_{size}",
                persist_directory=str(tmp_path / "chroma_rag"),
            )
            rag = RAGService(vector_store=store, embedding_provider=embedder, settings=settings)

            # 1. Measure ingestion / indexing time for dataset size N
            sampler = ProcessTelemetrySampler().start()
            ingest_start = time.perf_counter()
            ingest_failures = 0
            for idx in range(size):
                try:
                    await rag.ingest_text(
                        content=_synthetic_document(idx),
                        filename=f"kb-{idx}.txt",
                        metadata={"source": "bench-corpus", "doc_index": idx},
                    )
                except Exception:
                    ingest_failures += 1
            ingest_ms = (time.perf_counter() - ingest_start) * 1000.0
            ingest_tel = sampler.stop()
            records.append(
                ScenarioBenchmarkRecord(
                    scenario="rag_retrieval",
                    case_name=f"ingest_{size}_docs",
                    category="rag",
                    execution_mode=f"local-chroma-{config.embedding_provider}-embed",
                    iterations=size,
                    warmup_iterations=0,
                    success_count=size - ingest_failures,
                    failure_count=ingest_failures,
                    timeout_count=0,
                    error_rate=round(ingest_failures / max(1, size), 4),
                    timeout_rate=0.0,
                    throughput_rps=round(size / max(1e-6, ingest_ms / 1000.0), 2),
                    wall_time_ms=ingest_tel.wall_time_ms,
                    latency=compute_latency_stats([ingest_ms / max(1, size)]),
                    cpu_pct_single_core=ingest_tel.cpu_pct_single_core,
                    cpu_pct_of_host=ingest_tel.cpu_pct_of_host,
                    rss_mb=ingest_tel.rss_mb,
                    peak_rss_mb=ingest_tel.peak_rss_mb,
                    delta_rss_mb=ingest_tel.delta_rss_mb,
                    metadata={"dataset_size": size, "total_ingest_ms": round(ingest_ms, 2)},
                )
            )

            # 2. Cold first query vs warmed hybrid retrieval (for smallest dataset size)
            if size == sizes[0]:
                cold_start = time.perf_counter()
                cold_res = await rag.retrieve(query=queries[0], top_k=5, strategy="hybrid")
                cold_ms = (time.perf_counter() - cold_start) * 1000.0
                records.append(
                    ScenarioBenchmarkRecord(
                        scenario="rag_retrieval",
                        case_name=f"cold_query_{size}_top5",
                        category="rag",
                        execution_mode=f"local-chroma-{config.embedding_provider}-embed",
                        iterations=1,
                        warmup_iterations=0,
                        success_count=1 if cold_res else 0,
                        failure_count=0 if cold_res else 1,
                        timeout_count=0,
                        error_rate=0.0 if cold_res else 1.0,
                        timeout_rate=0.0,
                        throughput_rps=round(1000.0 / max(1e-6, cold_ms), 2),
                        wall_time_ms=round(cold_ms, 4),
                        latency=compute_latency_stats([cold_ms]),
                        metadata={"dataset_size": size, "top_k": 5, "strategy": "hybrid"},
                    )
                )

            # 3. Semantic retrieval at default top_k=5
            sem_counter = 0

            async def _run_semantic() -> bool:
                nonlocal sem_counter
                q = queries[sem_counter % len(queries)]
                sem_counter += 1
                res = await rag.retrieve(query=q, top_k=5, strategy="semantic")
                return len(res) > 0

            records.append(
                await run_timed_case(
                    scenario="rag_retrieval",
                    case_name=f"semantic_{size}_top5",
                    category="rag",
                    execution_mode=f"local-chroma-{config.embedding_provider}-embed",
                    iterations=q_iterations,
                    warmup_iterations=min(2, config.warmup_iterations),
                    fn=_run_semantic,
                    extra_metadata={"dataset_size": size, "top_k": 5, "strategy": "semantic"},
                )
            )

            # 4. Hybrid RRF retrieval across top_k values (full sweep on largest, top_k=5 else)
            top_ks = config.rag.top_k_values if size == sizes[-1] else [5]
            for top_k in top_ks:
                hyb_counter = 0

                async def _run_hybrid(k_val: int = top_k) -> bool:
                    nonlocal hyb_counter
                    q = queries[hyb_counter % len(queries)]
                    hyb_counter += 1
                    res = await rag.retrieve(query=q, top_k=k_val, strategy="hybrid")
                    return len(res) > 0

                records.append(
                    await run_timed_case(
                        scenario="rag_retrieval",
                        case_name=f"hybrid_rrf_{size}_top{top_k}",
                        category="rag",
                        execution_mode=f"local-chroma-{config.embedding_provider}-embed",
                        iterations=q_iterations,
                        warmup_iterations=min(2, config.warmup_iterations),
                        fn=_run_hybrid,
                        extra_metadata={
                            "dataset_size": size,
                            "top_k": top_k,
                            "strategy": "hybrid",
                        },
                    )
                )
            release_chroma_handles(store)

    # Optional Local ONNX single-embedder latency probe (strictly offline-safe)
    if config.probe_local_onnx and config.embedding_provider == "mock":
        onnx_provider = LocalEmbeddingProvider()
        onnx_cache_dir = Path.home() / ".cache" / "chroma" / "onnx_models" / "all-MiniLM-L6-v2"
        onnx_path_ok = onnx_cache_dir.exists()
        if onnx_path_ok:
            try:
                samples: List[float] = []
                for idx in range(min(5, config.iterations)):
                    t0 = time.perf_counter()
                    await asyncio.wait_for(
                        onnx_provider.embed_query(queries[idx % len(queries)]),
                        timeout=10.0,
                    )
                    samples.append((time.perf_counter() - t0) * 1000.0)
                stats = compute_latency_stats(samples)
                records.append(
                    ScenarioBenchmarkRecord(
                        scenario="rag_retrieval",
                        case_name="local_onnx_embed_query",
                        category="rag",
                        execution_mode="local-onnx-cached",
                        iterations=len(samples),
                        warmup_iterations=0,
                        success_count=len(samples),
                        failure_count=0,
                        timeout_count=0,
                        error_rate=0.0,
                        timeout_rate=0.0,
                        throughput_rps=round(len(samples) / max(1e-6, sum(samples) / 1000.0), 2),
                        wall_time_ms=round(sum(samples), 4),
                        latency=stats,
                        metadata={"dimension": onnx_provider.dimension},
                    )
                )
            except Exception as exc:
                records.append(
                    ScenarioBenchmarkRecord(
                        scenario="rag_retrieval",
                        case_name="local_onnx_embed_query",
                        category="rag",
                        execution_mode="unavailable-offline",
                        iterations=1,
                        warmup_iterations=0,
                        success_count=0,
                        failure_count=1,
                        timeout_count=0,
                        error_rate=1.0,
                        timeout_rate=0.0,
                        throughput_rps=0.0,
                        wall_time_ms=0.0,
                        latency=compute_latency_stats([]),
                        metadata={"reason": str(exc)},
                    )
                )

    return records
