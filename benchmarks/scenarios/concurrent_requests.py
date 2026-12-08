"""Scenario E: Concurrent authenticated FastAPI API load & capacity benchmarks."""

from __future__ import annotations

import asyncio
import tempfile
import time
from collections import Counter
from pathlib import Path
from typing import Any, Dict, List, Optional
from uuid import uuid4

import httpx
from langgraph.checkpoint.memory import MemorySaver

from benchmarks.config.loader import BenchmarkConfig
from benchmarks.reporting.metrics import (
    ProcessTelemetrySampler,
    ScenarioBenchmarkRecord,
    compute_latency_stats,
)
from benchmarks.scenarios.common import (
    build_benchmark_settings,
    mint_benchmark_jwt,
    release_chroma_handles,
    reset_benchmark_singletons,
)
from src.app.core.config import get_settings
from src.app.main import create_app
from src.app.memory.service import MemoryService, get_memory_service
from src.app.memory.stores.chroma_memory_store import ChromaMemoryStore
from src.app.memory.working_memory import get_checkpointer
from src.app.rag.chroma_store import ChromaVectorStore
from src.app.rag.embeddings import MockEmbeddingProvider
from src.app.rag.service import RAGService, get_rag_service


async def _execute_load_level(
    *,
    client: httpx.AsyncClient,
    endpoint: str,
    headers: Dict[str, str],
    concurrency: int,
    total_requests: int,
    timeout_seconds: float,
    execution_mode: str,
) -> ScenarioBenchmarkRecord:
    """Dispatch `total_requests` async HTTP requests with max `concurrency` in flight."""
    semaphore = asyncio.Semaphore(concurrency)
    samples_ms: List[float] = []
    status_counts: Counter[str] = Counter()
    timeout_count = 0
    failure_count = 0
    success_count = 0

    async def _one_req(idx: int) -> None:
        nonlocal timeout_count, failure_count, success_count
        if endpoint.endswith("/orchestration/run"):
            payload: Dict[str, Any] = {
                "task": f"Benchmark concurrent request {idx}: summarize orchestration status.",
                "thread_id": f"bench-conc-{concurrency}-{idx}-{uuid4().hex[:6]}",
                "scope_id": "bench-load",
            }
        elif endpoint.endswith("/agent/run"):
            payload = {"task": f"Benchmark agent request {idx}: summarize status."}
        else:
            payload = {}

        async with semaphore:
            t0 = time.perf_counter()
            try:
                if payload:
                    resp = await asyncio.wait_for(
                        client.post(endpoint, json=payload, headers=headers),
                        timeout=timeout_seconds,
                    )
                else:
                    resp = await asyncio.wait_for(
                        client.get(endpoint, headers=headers),
                        timeout=timeout_seconds,
                    )
                elapsed_ms = (time.perf_counter() - t0) * 1000.0
                samples_ms.append(elapsed_ms)
                status_counts[str(resp.status_code)] += 1
                if 200 <= resp.status_code < 300:
                    success_count += 1
                else:
                    failure_count += 1
            except TimeoutError:
                elapsed_ms = (time.perf_counter() - t0) * 1000.0
                samples_ms.append(elapsed_ms)
                timeout_count += 1
                failure_count += 1
                status_counts["timeout"] += 1
            except Exception:
                elapsed_ms = (time.perf_counter() - t0) * 1000.0
                samples_ms.append(elapsed_ms)
                failure_count += 1
                status_counts["exception"] += 1

    sampler = ProcessTelemetrySampler().start()
    await asyncio.gather(*(_one_req(i) for i in range(total_requests)))
    telemetry = sampler.stop()

    wall_s = max(1e-9, telemetry.wall_time_ms / 1000.0)
    stats = compute_latency_stats(samples_ms)
    return ScenarioBenchmarkRecord(
        scenario="concurrent_requests",
        case_name=f"c{concurrency}_{endpoint.strip('/').replace('/', '_')}",
        category="concurrency",
        execution_mode=execution_mode,
        iterations=total_requests,
        warmup_iterations=0,
        success_count=success_count,
        failure_count=failure_count,
        timeout_count=timeout_count,
        error_rate=round(failure_count / max(1, total_requests), 4),
        timeout_rate=round(timeout_count / max(1, total_requests), 4),
        throughput_rps=round(total_requests / wall_s, 2),
        wall_time_ms=telemetry.wall_time_ms,
        latency=stats,
        cpu_pct_single_core=telemetry.cpu_pct_single_core,
        cpu_pct_of_host=telemetry.cpu_pct_of_host,
        rss_mb=telemetry.rss_mb,
        peak_rss_mb=telemetry.peak_rss_mb,
        delta_rss_mb=telemetry.delta_rss_mb,
        metadata={
            "concurrency": concurrency,
            "endpoint": endpoint,
            "status_distribution": dict(status_counts),
        },
    )


async def run_concurrent_requests_benchmarks(
    config: BenchmarkConfig,
    *,
    endpoint: str = "/api/v1/orchestration/run",
    base_url: Optional[str] = None,
    auth_token: Optional[str] = None,
    concurrency_override: Optional[List[int]] = None,
    requests_override: Optional[int] = None,
) -> List[ScenarioBenchmarkRecord]:
    """Run authenticated concurrent API load benchmarks over FastAPI ASGI or external URL."""
    levels = concurrency_override or list(config.concurrency.levels)
    cap = config.concurrency.max_requests_cap
    records: List[ScenarioBenchmarkRecord] = []

    if base_url:
        headers = {"Authorization": f"Bearer {auth_token}"} if auth_token else {}
        async with httpx.AsyncClient(
            base_url=base_url,
            timeout=config.concurrency.timeout_seconds,
        ) as client:
            for c in levels:
                n_req = min(cap, requests_override or max(c, config.concurrency.requests_per_level))
                records.append(
                    await _execute_load_level(
                        client=client,
                        endpoint=endpoint,
                        headers=headers,
                        concurrency=c,
                        total_requests=n_req,
                        timeout_seconds=config.concurrency.timeout_seconds,
                        execution_mode="live-http",
                    )
                )
        return records

    reset_benchmark_singletons()
    with tempfile.TemporaryDirectory(prefix="phase_h_conc_", ignore_cleanup_errors=True) as tmp:
        tmp_path = Path(tmp)
        settings = build_benchmark_settings(tmp_path, mcp_enabled=True)
        embedder = MockEmbeddingProvider(dimension=32)
        rag_store = ChromaVectorStore(
            collection_name="bench_conc_kb",
            persist_directory=str(tmp_path / "chroma_rag"),
        )
        rag_service = RAGService(
            vector_store=rag_store, embedding_provider=embedder, settings=settings
        )
        mem_store = ChromaMemoryStore(
            collection_name="bench_conc_mem",
            persist_directory=str(tmp_path / "chroma_mem"),
            embedding_provider=embedder,
        )
        mem_service = MemoryService(store=mem_store, settings=settings)
        checkpointer = MemorySaver()

        app = create_app()
        app.dependency_overrides[get_settings] = lambda: settings
        app.dependency_overrides[get_rag_service] = lambda: rag_service
        app.dependency_overrides[get_memory_service] = lambda: mem_service
        app.dependency_overrides[get_checkpointer] = lambda: checkpointer

        token = mint_benchmark_jwt(user_id="bench-load-user", roles=["admin"])
        headers = {"Authorization": f"Bearer {token}"}

        async with app.router.lifespan_context(app):
            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(
                transport=transport,
                base_url="http://benchmark.local",
                timeout=config.concurrency.timeout_seconds,
            ) as client:
                # Single warmup call outside timing
                await client.post(
                    endpoint,
                    json={"task": "Warmup request", "thread_id": "bench-warmup"},
                    headers=headers,
                )
                for c in levels:
                    n_req = min(
                        cap, requests_override or max(c, config.concurrency.requests_per_level)
                    )
                    records.append(
                        await _execute_load_level(
                            client=client,
                            endpoint=endpoint,
                            headers=headers,
                            concurrency=c,
                            total_requests=n_req,
                            timeout_seconds=config.concurrency.timeout_seconds,
                            execution_mode="mock-llm-inprocess-asgi",
                        )
                    )
        release_chroma_handles(rag_store, mem_store)

    reset_benchmark_singletons()
    return records
