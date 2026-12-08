"""Scenario F: Controlled failure, timeout, guardrail, and cancellation benchmarks."""

from __future__ import annotations

import asyncio
import tempfile
import time
from pathlib import Path
from typing import Any, Dict, List, Optional
from unittest.mock import AsyncMock

from langgraph.checkpoint.memory import MemorySaver

from benchmarks.config.loader import BenchmarkConfig
from benchmarks.reporting.metrics import (
    ProcessTelemetrySampler,
    ScenarioBenchmarkRecord,
    compute_latency_stats,
)
from benchmarks.scenarios.common import (
    InstrumentedLLMProvider,
    build_benchmark_settings,
    release_chroma_handles,
    run_timed_case,
)
from src.app.core.logging import get_execution_id, reset_execution_id, set_execution_id
from src.app.llm.base import LLMProvider
from src.app.llm.providers.mock import MockLLMProvider
from src.app.models.schemas.llm import LLMResponse
from src.app.rag.chroma_store import ChromaVectorStore
from src.app.rag.embeddings import MockEmbeddingProvider
from src.app.rag.service import RAGService
from src.app.services.mcp_service import MCPService
from src.app.services.orchestration_service import run_orchestrated_task
from src.app.tools.base import BaseTool, ToolResult
from src.app.tools.calculator import CalculatorTool
from src.app.tools.execution_context import ToolExecutionContext
from src.app.tools.guardrails import ToolGuardrails
from src.app.tools.registry import ToolRegistry


class _SlowBenchmarkTool(BaseTool):
    """Benchmark-only tool simulating bounded blocking/async delay to verify timeout enforcement."""

    name = "slow_bench_tool"
    description = "Simulates a slow external tool for timeout verification."
    parameters_schema = {
        "type": "object",
        "properties": {"delay_s": {"type": "number"}},
    }

    def __init__(self, delay_s: float) -> None:
        self.delay_s = delay_s

    async def execute(self, **kwargs: Any) -> ToolResult:
        delay = float(kwargs.get("delay_s", self.delay_s))
        await asyncio.sleep(delay)
        return ToolResult(success=True, data={"completed_after": delay})


class _SlowDelayLLMProvider(LLMProvider):
    """Mock provider wrapper injecting controlled async latency."""

    def __init__(self, delay_s: float) -> None:
        self.delay_s = delay_s
        self.model = "mock-slow"
        self.inner = MockLLMProvider(
            handler=lambda msgs, tools: LLMResponse(
                content='{"next_agent": "final", "reasoning": "slow mock"}',
                model="mock-slow",
                finish_reason="stop",
            )
        )

    async def generate(
        self,
        messages: List[Dict[str, Any]],
        tools: Optional[List[Dict[str, Any]]] = None,
    ) -> LLMResponse:
        await asyncio.sleep(self.delay_s)
        return await self.inner.generate(messages=messages, tools=tools)


async def run_failure_recovery_benchmarks(config: BenchmarkConfig) -> List[ScenarioBenchmarkRecord]:
    """Benchmark timeout enforcement, tool guardrails, MCP/RAG faults, and task cancellation."""
    records: List[ScenarioBenchmarkRecord] = []
    iters = max(2, config.failure_recovery.iterations)
    slow_delay = config.failure_recovery.slow_llm_delay_seconds
    timeout_s = config.failure_recovery.timeout_seconds

    with tempfile.TemporaryDirectory(prefix="phase_h_fail_", ignore_cleanup_errors=True) as tmp:
        tmp_path = Path(tmp)
        settings = build_benchmark_settings(
            tmp_path,
            mcp_enabled=True,
            tool_execution_timeout=timeout_s,
        )
        checkpointer = MemorySaver()

        # 1. Slow LLM completion within deadline
        slow_provider = InstrumentedLLMProvider(_SlowDelayLLMProvider(delay_s=slow_delay))

        async def _run_slow_llm() -> bool:
            resp = await run_orchestrated_task(
                task="Respond after controlled LLM delay.",
                settings=settings,
                provider=slow_provider,
                checkpointer=checkpointer,
            )
            return resp.status == "completed"

        records.append(
            await run_timed_case(
                scenario="failure_recovery",
                case_name="slow_llm_graceful_completion",
                category="failure_recovery",
                execution_mode="simulated-failure",
                iterations=iters,
                warmup_iterations=0,
                fn=_run_slow_llm,
                provider=slow_provider,
                extra_metadata={"injected_delay_ms": round(slow_delay * 1000.0, 2)},
            )
        )

        # 2. LLM call timeout detection latency
        hanging_provider = _SlowDelayLLMProvider(delay_s=max(0.5, timeout_s * 10.0))

        async def _run_llm_timeout() -> bool:
            try:
                await asyncio.wait_for(
                    hanging_provider.generate([{"role": "user", "content": "slow test"}]),
                    timeout=timeout_s,
                )
                return False
            except asyncio.TimeoutError:
                return True

        records.append(
            await run_timed_case(
                scenario="failure_recovery",
                case_name="llm_timeout_detection",
                category="failure_recovery",
                execution_mode="simulated-failure",
                iterations=iters,
                warmup_iterations=0,
                fn=_run_llm_timeout,
                extra_metadata={"configured_timeout_ms": round(timeout_s * 1000.0, 2)},
            )
        )

        # 3. Generic ToolRegistry timeout enforcement
        timeout_registry = ToolRegistry(
            guardrails=ToolGuardrails(max_input_size_bytes=4096, max_output_size_bytes=4096),
            tool_timeout_seconds=timeout_s,
        )
        timeout_registry.register(_SlowBenchmarkTool(delay_s=max(0.5, timeout_s * 10.0)))

        async def _run_tool_timeout() -> bool:
            res = await timeout_registry.execute(
                "slow_bench_tool",
                {"delay_s": max(0.5, timeout_s * 10.0)},
                context=ToolExecutionContext(max_tool_calls=5),
            )
            return (not res.success) and ("timed out" in (res.error or "").lower())

        records.append(
            await run_timed_case(
                scenario="failure_recovery",
                case_name="tool_timeout_enforcement",
                category="failure_recovery",
                execution_mode="simulated-failure",
                iterations=iters,
                warmup_iterations=0,
                fn=_run_tool_timeout,
                extra_metadata={"configured_timeout_ms": round(timeout_s * 1000.0, 2)},
            )
        )

        # 4. Tool validation & guardrail failure handling
        guard_registry = ToolRegistry(
            guardrails=ToolGuardrails(max_input_size_bytes=1024, max_output_size_bytes=4096),
            tool_timeout_seconds=5.0,
        )
        guard_registry.register(CalculatorTool())

        async def _run_tool_validation_fail() -> bool:
            res = await guard_registry.execute(
                "calculator",
                {"expression": "x" * 2048},
                context=ToolExecutionContext(max_tool_calls=5),
            )
            return not res.success

        records.append(
            await run_timed_case(
                scenario="failure_recovery",
                case_name="tool_guardrail_rejection",
                category="failure_recovery",
                execution_mode="simulated-failure",
                iterations=iters,
                warmup_iterations=0,
                fn=_run_tool_validation_fail,
            )
        )

        # 5. Shut down / disconnected MCP server failing on reconnect
        stopped_mcp = MCPService(settings)
        await stopped_mcp.initialize()
        mcp_registry = ToolRegistry(tool_timeout_seconds=5.0)
        stopped_mcp.register_tools_into(mcp_registry)
        await stopped_mcp.shutdown()
        mcp_tool = mcp_registry.get("mcp.local.calculator")
        if mcp_tool is not None and hasattr(mcp_tool, "client"):
            mcp_tool.client.connect = AsyncMock(  # type: ignore[method-assign]
                side_effect=ConnectionError("Simulated MCP server unreachable")
            )

        async def _run_mcp_unavailable() -> bool:
            res = await mcp_registry.execute(
                "mcp.local.calculator",
                {"expression": "1 + 2"},
                context=ToolExecutionContext(max_tool_calls=5),
            )
            return not res.success

        records.append(
            await run_timed_case(
                scenario="failure_recovery",
                case_name="mcp_unavailable_failure",
                category="failure_recovery",
                execution_mode="simulated-failure",
                iterations=iters,
                warmup_iterations=0,
                fn=_run_mcp_unavailable,
            )
        )

        # 6. RAG retrieval failure propagation
        rag_store = ChromaVectorStore(
            collection_name="bench_fail_rag",
            persist_directory=str(tmp_path / "chroma_fail_rag"),
        )
        rag_service = RAGService(
            vector_store=rag_store,
            embedding_provider=MockEmbeddingProvider(dimension=16),
            settings=settings,
        )
        rag_service.retriever.retrieve = AsyncMock(  # type: ignore[method-assign]
            side_effect=RuntimeError("Simulated vector store backend outage")
        )

        async def _run_rag_failure() -> bool:
            try:
                await rag_service.retrieve(query="failure test", top_k=3)
                return False
            except RuntimeError:
                return True

        records.append(
            await run_timed_case(
                scenario="failure_recovery",
                case_name="rag_retrieval_failure_propagation",
                category="failure_recovery",
                execution_mode="simulated-failure",
                iterations=iters,
                warmup_iterations=0,
                fn=_run_rag_failure,
            )
        )

        # 7. Asyncio task cancellation & execution_id cleanup during in-flight orchestration
        cancel_samples: List[float] = []
        cancel_success = 0
        cancel_failures = 0
        sampler = ProcessTelemetrySampler().start()

        for idx in range(iters):
            token = set_execution_id(f"bench-cancel-{idx}")
            slow_cancel_provider = _SlowDelayLLMProvider(delay_s=max(0.4, timeout_s * 6.0))
            t0 = time.perf_counter()
            task = asyncio.create_task(
                run_orchestrated_task(
                    task="Long task that gets cancelled mid-flight.",
                    settings=settings,
                    provider=slow_cancel_provider,
                    checkpointer=checkpointer,
                )
            )
            await asyncio.sleep(min(0.02, timeout_s / 2.0))
            task.cancel()
            try:
                await task
                cancel_failures += 1
            except asyncio.CancelledError:
                cancel_success += 1
            finally:
                reset_execution_id(token)
            cancel_samples.append((time.perf_counter() - t0) * 1000.0)

        cancel_tel = sampler.stop()
        records.append(
            ScenarioBenchmarkRecord(
                scenario="failure_recovery",
                case_name="orchestration_cancellation_propagation",
                category="failure_recovery",
                execution_mode="simulated-failure",
                iterations=iters,
                warmup_iterations=0,
                success_count=cancel_success,
                failure_count=cancel_failures,
                timeout_count=0,
                error_rate=round(cancel_failures / max(1, iters), 4),
                timeout_rate=0.0,
                throughput_rps=round(iters / max(1e-6, cancel_tel.wall_time_ms / 1000.0), 2),
                wall_time_ms=cancel_tel.wall_time_ms,
                latency=compute_latency_stats(cancel_samples),
                cpu_pct_single_core=cancel_tel.cpu_pct_single_core,
                cpu_pct_of_host=cancel_tel.cpu_pct_of_host,
                rss_mb=cancel_tel.rss_mb,
                peak_rss_mb=cancel_tel.peak_rss_mb,
                metadata={"execution_id_clean_after_cancel": get_execution_id() is None},
            )
        )
        release_chroma_handles(rag_store)

    return records
