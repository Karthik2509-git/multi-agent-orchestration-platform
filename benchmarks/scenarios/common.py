"""Shared runtime helpers, provider instrumentation, and auth fixtures for benchmarks."""

from __future__ import annotations

import asyncio
import time
from pathlib import Path
from typing import Any, Awaitable, Callable, Dict, List, Optional, Tuple

import jwt

from benchmarks.config.loader import REAL_PROVIDERS, BenchmarkConfig
from benchmarks.reporting.metrics import (
    ProcessTelemetrySampler,
    ScenarioBenchmarkRecord,
    compute_latency_stats,
)
from src.app.auth import clear_auth_caches, reset_ownership_service
from src.app.core.config import Settings
from src.app.llm.base import LLMProvider
from src.app.llm.factory import get_llm_provider
from src.app.llm.providers.mock import MockLLMProvider
from src.app.memory.service import reset_memory_service
from src.app.memory.working_memory import reset_checkpointer
from src.app.models.schemas.llm import LLMResponse
from src.app.rag.service import reset_rag_service
from src.app.services.mcp_service import reset_mcp_service

BENCHMARK_JWT_SECRET = "phase-h-benchmark-jwt-signing-secret-32chars!"
BENCHMARK_JWT_ISSUER = "https://idp.benchmark.local"
BENCHMARK_JWT_AUDIENCE = "multi-agent-platform-benchmark"


class InstrumentedLLMProvider(LLMProvider):
    """Wraps any LLMProvider to isolate provider latency and genuine reported tokens."""

    def __init__(
        self,
        inner: LLMProvider,
        simulated_delay_seconds: float = 0.0,
    ) -> None:
        self.inner = inner
        self.simulated_delay_seconds = simulated_delay_seconds
        self.model = getattr(inner, "model", "unknown")
        self.latencies_ms: List[float] = []
        self.prompt_tokens_total: int = 0
        self.completion_tokens_total: int = 0
        self.total_tokens_total: int = 0
        self.calls_with_token_usage: int = 0
        self.total_calls: int = 0

    def reset_metrics(self) -> None:
        self.latencies_ms.clear()
        self.prompt_tokens_total = 0
        self.completion_tokens_total = 0
        self.total_tokens_total = 0
        self.calls_with_token_usage = 0
        self.total_calls = 0

    def drain_metrics(self) -> Tuple[List[float], Optional[Dict[str, Any]], int]:
        """Return captured provider latencies (ms), real token usage if present, and call count."""
        latencies = list(self.latencies_ms)
        call_count = self.total_calls
        usage: Optional[Dict[str, Any]] = None
        if self.calls_with_token_usage > 0:
            usage = {
                "calls_with_usage": self.calls_with_token_usage,
                "prompt_tokens": self.prompt_tokens_total,
                "completion_tokens": self.completion_tokens_total,
                "total_tokens": self.total_tokens_total,
            }
        self.reset_metrics()
        return latencies, usage, call_count

    async def generate(
        self,
        messages: List[Dict[str, Any]],
        tools: Optional[List[Dict[str, Any]]] = None,
    ) -> LLMResponse:
        start = time.perf_counter()
        if self.simulated_delay_seconds > 0:
            await asyncio.sleep(self.simulated_delay_seconds)
        resp = await self.inner.generate(messages=messages, tools=tools)
        elapsed_ms = (time.perf_counter() - start) * 1000.0
        self.latencies_ms.append(elapsed_ms)
        self.total_calls += 1

        # Record ONLY genuine provider-reported token fields; never fabricate estimates
        p_tok = getattr(resp, "prompt_tokens", None)
        c_tok = getattr(resp, "completion_tokens", None)
        t_tok = getattr(resp, "total_tokens", None)
        if p_tok is not None or c_tok is not None or t_tok is not None:
            self.calls_with_token_usage += 1
            self.prompt_tokens_total += int(p_tok or 0)
            self.completion_tokens_total += int(c_tok or 0)
            self.total_tokens_total += int(
                t_tok if t_tok is not None else (int(p_tok or 0) + int(c_tok or 0))
            )

        return resp


def create_benchmark_provider(
    config: BenchmarkConfig,
    handler: Optional[
        Callable[[List[Dict[str, Any]], Optional[List[Dict[str, Any]]]], LLMResponse]
    ] = None,
) -> InstrumentedLLMProvider:
    """Create an instrumented provider adhering strictly to offline-first safety rules."""
    if config.provider == "mock":
        inner: LLMProvider = MockLLMProvider(handler=handler)
        return InstrumentedLLMProvider(
            inner=inner,
            simulated_delay_seconds=config.mock_simulated_latency_ms / 1000.0,
        )

    if config.provider in REAL_PROVIDERS:
        if not config.allow_real_provider:
            raise PermissionError(
                f"Blocked real LLM provider '{config.provider}': pass --allow-real-provider "
                "and enable allow_real_provider in config."
            )
        provider_cfg = config.real_providers.get(config.provider, {})
        if not provider_cfg.get("enabled", False):
            raise PermissionError(
                f"Real provider '{config.provider}' is disabled in benchmark_config.yaml."
            )
        settings = Settings(llm_provider=config.provider)
        return InstrumentedLLMProvider(inner=get_llm_provider(settings))

    raise ValueError(f"Unsupported benchmark provider: {config.provider}")


def build_benchmark_settings(
    tmp_dir: Path,
    *,
    mcp_enabled: bool = True,
    max_tool_calls_per_run: int = 10,
    tool_execution_timeout: float = 30.0,
) -> Settings:
    """Construct isolated Settings for Phase H benchmarking without external infra."""
    return Settings(
        app_env="testing",
        log_level="WARNING",
        checkpoint_backend="memory",
        llm_provider="mock",
        rag_enabled=True,
        rag_embedding_provider="mock",
        rag_persist_directory=str(tmp_dir / "chroma_rag"),
        memory_enabled=True,
        memory_persist_directory=str(tmp_dir / "chroma_mem"),
        memory_similarity_threshold=0.0,
        mcp_enabled=mcp_enabled,
        mcp_local_server_enabled=mcp_enabled,
        mcp_local_server_name="local",
        mcp_allowed_tools=["mcp.local.calculator", "mcp.local.text_stats"],
        telemetry_enabled=True,
        telemetry_exporter="memory",
        telemetry_record_payloads=False,
        max_tool_calls_per_run=max_tool_calls_per_run,
        tool_failure_disable_threshold=3,
        tool_execution_timeout=tool_execution_timeout,
        auth_mode="jwt",
        jwt_secret_key=BENCHMARK_JWT_SECRET,
        jwt_issuer=BENCHMARK_JWT_ISSUER,
        jwt_audience=BENCHMARK_JWT_AUDIENCE,
    )


def mint_benchmark_jwt(
    user_id: str = "bench-operator",
    roles: Optional[List[str]] = None,
    tenant_id: str = "tenant-bench",
) -> str:
    """Mint a short-lived HS256 JWT token matching build_benchmark_settings."""
    now = int(time.time())
    payload = {
        "sub": user_id,
        "roles": roles or ["admin"],
        "tenant_id": tenant_id,
        "iss": BENCHMARK_JWT_ISSUER,
        "aud": BENCHMARK_JWT_AUDIENCE,
        "iat": now,
        "nbf": now - 5,
        "exp": now + 3600,
    }
    return jwt.encode(payload, BENCHMARK_JWT_SECRET, algorithm="HS256")


def reset_benchmark_singletons() -> None:
    """Clear platform singletons cleanly between scenarios."""
    clear_auth_caches()
    reset_ownership_service()
    reset_memory_service()
    reset_rag_service()
    reset_mcp_service()
    reset_checkpointer()


def release_chroma_handles(*stores: Any) -> None:
    """Best-effort release of ChromaDB HNSW/SQLite handles for temp cleanup on Windows."""
    import gc

    for store in stores:
        client = getattr(store, "_client", None) or getattr(store, "client", None)
        if client is not None and hasattr(client, "clear_system_cache"):
            try:
                client.clear_system_cache()
            except Exception:
                pass
    try:
        from chromadb.api.shared_system_client import SharedSystemClient

        SharedSystemClient.clear_system_cache()
    except Exception:
        pass
    gc.collect()


async def run_timed_case(
    *,
    scenario: str,
    case_name: str,
    category: str,
    execution_mode: str,
    iterations: int,
    warmup_iterations: int,
    fn: Callable[[], Awaitable[bool]],
    provider: Optional[InstrumentedLLMProvider] = None,
    baseline_latency_ms: Optional[float] = None,
    extra_metadata: Optional[Dict[str, Any]] = None,
) -> ScenarioBenchmarkRecord:
    """Execute warmup + measured async iterations and build a normalized benchmark record."""
    for _ in range(warmup_iterations):
        try:
            await fn()
        except Exception:
            pass

    if provider is not None:
        provider.reset_metrics()

    sampler = ProcessTelemetrySampler().start()
    samples_ms: List[float] = []
    success_count = 0
    failure_count = 0
    timeout_count = 0

    for _ in range(iterations):
        start = time.perf_counter()
        try:
            ok = await fn()
            if ok:
                success_count += 1
            else:
                failure_count += 1
        except TimeoutError:
            failure_count += 1
            timeout_count += 1
        except Exception:
            failure_count += 1
        samples_ms.append((time.perf_counter() - start) * 1000.0)

    telemetry = sampler.stop()
    wall_s = max(1e-9, telemetry.wall_time_ms / 1000.0)
    stats = compute_latency_stats(samples_ms)

    provider_stats = None
    token_usage = None
    llm_calls = 0
    if provider is not None:
        p_latencies, token_usage, llm_calls = provider.drain_metrics()
        if p_latencies:
            provider_stats = compute_latency_stats(p_latencies)

    overhead_ms: Optional[float] = None
    if baseline_latency_ms is not None:
        overhead_ms = round(stats.p50_ms - baseline_latency_ms, 4)
    elif provider_stats is not None:
        overhead_ms = round(
            max(0.0, stats.mean_ms - (provider_stats.mean_ms * (llm_calls / max(1, iterations)))),
            4,
        )

    meta = dict(extra_metadata or {})
    if llm_calls:
        meta["avg_llm_calls"] = round(llm_calls / max(1, iterations), 2)

    return ScenarioBenchmarkRecord(
        scenario=scenario,
        case_name=case_name,
        category=category,
        execution_mode=execution_mode,
        iterations=iterations,
        warmup_iterations=warmup_iterations,
        success_count=success_count,
        failure_count=failure_count,
        timeout_count=timeout_count,
        error_rate=round(failure_count / max(1, iterations), 4),
        timeout_rate=round(timeout_count / max(1, iterations), 4),
        throughput_rps=round(iterations / wall_s, 2),
        wall_time_ms=telemetry.wall_time_ms,
        latency=stats,
        provider_latency_ms=provider_stats,
        orchestration_overhead_ms=overhead_ms,
        cpu_pct_single_core=telemetry.cpu_pct_single_core,
        cpu_pct_of_host=telemetry.cpu_pct_of_host,
        rss_mb=telemetry.rss_mb,
        peak_rss_mb=telemetry.peak_rss_mb,
        delta_rss_mb=telemetry.delta_rss_mb,
        token_usage=token_usage,
        metadata=meta,
    )
