"""Scenario B: End-to-end multi-agent orchestration benchmarks with node-level breakdown."""

from __future__ import annotations

import tempfile
import time
from collections import defaultdict
from pathlib import Path
from typing import Any, Dict, List
from uuid import uuid4

from langgraph.checkpoint.memory import MemorySaver

from benchmarks.config.loader import BenchmarkConfig
from benchmarks.reporting.metrics import ScenarioBenchmarkRecord, compute_latency_stats
from benchmarks.scenarios.common import (
    InstrumentedLLMProvider,
    ProcessTelemetrySampler,
    build_benchmark_settings,
    create_benchmark_provider,
    release_chroma_handles,
)
from src.app.agents.tool_calling_agent import ToolCallingAgent
from src.app.hitl.policies import EscalationPolicy
from src.app.models.schemas.llm import LLMResponse, ToolCall
from src.app.orchestration.graph import build_orchestration_graph
from src.app.orchestration.state import OrchestrationState
from src.app.rag.chroma_store import ChromaVectorStore
from src.app.rag.embeddings import MockEmbeddingProvider
from src.app.rag.service import RAGService
from src.app.services.mcp_service import MCPService
from src.app.tools.calculator import CalculatorTool
from src.app.tools.execution_context import ToolExecutionContext
from src.app.tools.http_tool import SafeHTTPGetTool
from src.app.tools.knowledge_search import KnowledgeSearchTool
from src.app.tools.registry import ToolRegistry


def _route_handler_for_sequence(
    route_sequence: List[str], tool_for_agent: Dict[str, ToolCall] | None = None
):
    """Build deterministic stateless MockLLM handler driving a target orchestration route."""
    tool_map = tool_for_agent or {}

    def _handler(messages: List[Dict[str, Any]], tools: Any) -> LLMResponse:
        sys_msg = messages[0].get("content", "") if messages else ""
        user_msg = messages[-1].get("content", "") if messages else ""

        if "AI Orchestration Supervisor" in sys_msg:
            completed = 0
            for agent_tag in ("[research]:", "[data]:", "[code]:"):
                if agent_tag in user_msg:
                    completed += 1
            next_target = route_sequence[completed] if completed < len(route_sequence) else "final"
            return LLMResponse(
                content=f'{{"next_agent": "{next_target}", "reasoning": "benchmark sequence"}}',
                model="mock-bench",
                finish_reason="stop",
            )

        if "Final Response Synthesizer" in sys_msg:
            return LLMResponse(
                content="Final orchestrated benchmark synthesis.",
                model="mock-bench",
                finish_reason="stop",
            )

        # Tool follow-up turn inside an agent
        if any(m.get("role") == "tool" for m in messages):
            return LLMResponse(
                content="Specialist completed task with tool result.",
                model="mock-bench",
                finish_reason="stop",
            )

        if "Research Agent" in sys_msg and "research" in tool_map:
            return LLMResponse(
                content=None,
                tool_calls=[tool_map["research"]],
                model="mock-bench",
                finish_reason="tool_calls",
            )
        if "Data Analysis Agent" in sys_msg and "data" in tool_map:
            return LLMResponse(
                content=None,
                tool_calls=[tool_map["data"]],
                model="mock-bench",
                finish_reason="tool_calls",
            )
        if "Code Specialist Agent" in sys_msg and "code" in tool_map:
            return LLMResponse(
                content=None,
                tool_calls=[tool_map["code"]],
                model="mock-bench",
                finish_reason="tool_calls",
            )

        return LLMResponse(
            content="Specialist benchmark analysis complete.",
            model="mock-bench",
            finish_reason="stop",
        )

    return _handler


async def _measure_workflow(
    *,
    case_name: str,
    config: BenchmarkConfig,
    graph: Any,
    provider: InstrumentedLLMProvider,
    task: str,
    single_agent_baseline_p50: float,
    expected_nodes: List[str],
    tool_calls_expected: int,
    execution_mode: str,
) -> ScenarioBenchmarkRecord:
    """Measure full orchestration run plus per-node breakdown via graph.astream updates."""

    async def _one_run(record_nodes: bool) -> tuple[bool, Dict[str, float]]:
        thread_id = f"bench-{case_name}-{uuid4().hex[:8]}"
        initial_state: OrchestrationState = {
            "task": task,
            "next_agent": "",
            "agent_results": {},
            "step_count": 0,
            "final_response": "",
            "requires_human_review": False,
            "human_approved": None,
            "metadata": {"scope_id": "bench"},
            "messages": [],
            "tool_execution_context": ToolExecutionContext(max_tool_calls=10),
        }
        node_timings: Dict[str, float] = {}
        ok = False
        prev_t = time.perf_counter()
        async for update in graph.astream(
            initial_state,
            config={"configurable": {"thread_id": thread_id}},
            stream_mode="updates",
        ):
            now_t = time.perf_counter()
            if isinstance(update, dict):
                for node_name, node_out in update.items():
                    if record_nodes:
                        node_timings[node_name] = node_timings.get(node_name, 0.0) + (
                            (now_t - prev_t) * 1000.0
                        )
                    if isinstance(node_out, dict) and node_out.get("final_answer"):
                        ok = True
            prev_t = now_t
        return ok, node_timings

    for _ in range(config.warmup_iterations):
        await _one_run(record_nodes=False)

    provider.reset_metrics()
    sampler = ProcessTelemetrySampler().start()
    samples_ms: List[float] = []
    node_totals: Dict[str, List[float]] = defaultdict(list)
    success_count = 0
    failure_count = 0

    for _ in range(config.iterations):
        start = time.perf_counter()
        try:
            ok, n_timings = await _one_run(record_nodes=True)
            if ok:
                success_count += 1
            else:
                failure_count += 1
            for node_name, dur_ms in n_timings.items():
                node_totals[node_name].append(dur_ms)
        except Exception:
            failure_count += 1
        samples_ms.append((time.perf_counter() - start) * 1000.0)

    telemetry = sampler.stop()
    wall_s = max(1e-9, telemetry.wall_time_ms / 1000.0)
    stats = compute_latency_stats(samples_ms)
    p_latencies, token_usage, llm_calls = provider.drain_metrics()
    provider_stats = compute_latency_stats(p_latencies) if p_latencies else None

    breakdown_ms = {
        node: round(sum(vals) / len(vals), 4) for node, vals in node_totals.items() if vals
    }

    return ScenarioBenchmarkRecord(
        scenario="orchestration",
        case_name=case_name,
        category="orchestration",
        execution_mode=execution_mode,
        iterations=config.iterations,
        warmup_iterations=config.warmup_iterations,
        success_count=success_count,
        failure_count=failure_count,
        timeout_count=0,
        error_rate=round(failure_count / max(1, config.iterations), 4),
        timeout_rate=0.0,
        throughput_rps=round(config.iterations / wall_s, 2),
        wall_time_ms=telemetry.wall_time_ms,
        latency=stats,
        provider_latency_ms=provider_stats,
        orchestration_overhead_ms=round(stats.p50_ms - single_agent_baseline_p50, 4),
        cpu_pct_single_core=telemetry.cpu_pct_single_core,
        cpu_pct_of_host=telemetry.cpu_pct_of_host,
        rss_mb=telemetry.rss_mb,
        peak_rss_mb=telemetry.peak_rss_mb,
        delta_rss_mb=telemetry.delta_rss_mb,
        token_usage=token_usage,
        metadata={
            "route_sequence": " -> ".join(expected_nodes),
            "node_count": len(breakdown_ms),
            "avg_llm_calls": round(llm_calls / max(1, config.iterations), 2),
            "tool_calls": tool_calls_expected,
            "breakdown_ms": breakdown_ms,
        },
    )


async def run_orchestration_benchmarks(config: BenchmarkConfig) -> List[ScenarioBenchmarkRecord]:
    """Benchmark all 5 multi-agent workflows and single-agent comparison overhead."""
    records: List[ScenarioBenchmarkRecord] = []
    mode = "mock-llm" if config.provider == "mock" else f"live-{config.provider}"

    with tempfile.TemporaryDirectory(prefix="phase_h_orch_", ignore_cleanup_errors=True) as tmp:
        tmp_path = Path(tmp)
        settings = build_benchmark_settings(tmp_path, mcp_enabled=True)

        # Single-agent baseline p50 for overhead comparison
        sa_provider = create_benchmark_provider(
            config,
            handler=lambda m, t: LLMResponse(
                content="Single agent done.", model="mock-bench", finish_reason="stop"
            ),
        )
        sa_agent = ToolCallingAgent(provider=sa_provider, registry=ToolRegistry(), max_iterations=2)
        sa_times: List[float] = []
        for _ in range(config.iterations):
            t0 = time.perf_counter()
            await sa_agent.run("Direct baseline task")
            sa_times.append((time.perf_counter() - t0) * 1000.0)
        single_agent_p50 = compute_latency_stats(sa_times).p50_ms

        checkpointer = MemorySaver()
        policy = EscalationPolicy(confidence_threshold=0.0, enabled=False)

        # Setup real disk-persisted ChromaDB RAG service with 40 docs for Workflow 4
        rag_dir = tmp_path / "chroma_orch_rag"
        embedder = MockEmbeddingProvider(dimension=32)
        vector_store = ChromaVectorStore(
            collection_name="bench_orch_kb",
            persist_directory=str(rag_dir),
        )
        rag_service = RAGService(
            vector_store=vector_store,
            embedding_provider=embedder,
            settings=settings,
        )
        docs = [
            f"Architecture document {i}: Multi-agent platform supports RAG, MCP, and LangGraph."
            for i in range(40)
        ]
        for idx, text in enumerate(docs):
            await rag_service.ingest_text(
                content=text,
                filename=f"doc-{idx}.txt",
                metadata={"source": "benchmark-seed"},
            )

        # Setup real in-process MCPService for Workflow 3
        mcp_service = MCPService(settings)
        await mcp_service.initialize()
        try:
            # Workflow 1: Supervisor -> Research -> Final
            p1 = create_benchmark_provider(
                config, handler=_route_handler_for_sequence(["research"])
            )
            g1 = build_orchestration_graph(
                provider=p1,
                http_tool=SafeHTTPGetTool(allowed_domains=["example.com"]),
                calculator=CalculatorTool(),
                checkpointer=checkpointer,
                hitl_policy=policy,
            )
            records.append(
                await _measure_workflow(
                    case_name="workflow_1_research",
                    config=config,
                    graph=g1,
                    provider=p1,
                    task="Research deployment tradeoffs.",
                    single_agent_baseline_p50=single_agent_p50,
                    expected_nodes=["supervisor", "research", "final"],
                    tool_calls_expected=0,
                    execution_mode=mode,
                )
            )

            # Workflow 2: Supervisor -> Data -> CalculatorTool -> Final
            p2 = create_benchmark_provider(
                config,
                handler=_route_handler_for_sequence(
                    ["data"],
                    tool_for_agent={
                        "data": ToolCall(
                            id="w2_c", name="calculator", arguments={"expression": "64 * 12"}
                        )
                    },
                ),
            )
            reg2 = ToolRegistry()
            reg2.register(CalculatorTool())
            g2 = build_orchestration_graph(
                provider=p2,
                calculator=CalculatorTool(),
                checkpointer=checkpointer,
                hitl_policy=policy,
                tool_registry=reg2,
            )
            records.append(
                await _measure_workflow(
                    case_name="workflow_2_data_calculator",
                    config=config,
                    graph=g2,
                    provider=p2,
                    task="Calculate 64 * 12 capacity units.",
                    single_agent_baseline_p50=single_agent_p50,
                    expected_nodes=["supervisor", "data", "calculator", "final"],
                    tool_calls_expected=1,
                    execution_mode=mode,
                )
            )

            # Workflow 3: Supervisor -> Code -> MCP Tool -> Final
            p3 = create_benchmark_provider(
                config,
                handler=_route_handler_for_sequence(
                    ["code"],
                    tool_for_agent={
                        "code": ToolCall(
                            id="w3_m",
                            name="mcp.local.calculator",
                            arguments={"expression": "8 * 16"},
                        )
                    },
                ),
            )
            reg3 = ToolRegistry()
            reg3.register(CalculatorTool())
            mcp_service.register_tools_into(reg3)
            g3 = build_orchestration_graph(
                provider=p3,
                calculator=CalculatorTool(),
                checkpointer=checkpointer,
                hitl_policy=policy,
                tool_registry=reg3,
            )
            records.append(
                await _measure_workflow(
                    case_name="workflow_3_code_mcp",
                    config=config,
                    graph=g3,
                    provider=p3,
                    task="Compute MCP buffer sizing via mcp.local.calculator.",
                    single_agent_baseline_p50=single_agent_p50,
                    expected_nodes=["supervisor", "code", "mcp.local.calculator", "final"],
                    tool_calls_expected=1,
                    execution_mode=mode,
                )
            )

            # Workflow 4: Supervisor -> Research -> KnowledgeSearchTool -> Final
            p4 = create_benchmark_provider(
                config,
                handler=_route_handler_for_sequence(
                    ["research"],
                    tool_for_agent={
                        "research": ToolCall(
                            id="w4_k",
                            name="knowledge_search",
                            arguments={"query": "LangGraph MCP RAG", "top_k": 3},
                        )
                    },
                ),
            )
            reg4 = ToolRegistry()
            reg4.register(KnowledgeSearchTool(rag_service=rag_service))
            g4 = build_orchestration_graph(
                provider=p4,
                checkpointer=checkpointer,
                hitl_policy=policy,
                tool_registry=reg4,
            )
            records.append(
                await _measure_workflow(
                    case_name="workflow_4_research_rag",
                    config=config,
                    graph=g4,
                    provider=p4,
                    task="Search platform architecture docs for LangGraph.",
                    single_agent_baseline_p50=single_agent_p50,
                    expected_nodes=["supervisor", "research", "knowledge_search", "final"],
                    tool_calls_expected=1,
                    execution_mode=mode,
                )
            )

            # Workflow 5: Supervisor -> Research -> Data -> Code -> Final
            p5 = create_benchmark_provider(
                config,
                handler=_route_handler_for_sequence(
                    ["research", "data", "code"],
                    tool_for_agent={
                        "data": ToolCall(
                            id="w5_c", name="calculator", arguments={"expression": "100 / 4"}
                        )
                    },
                ),
            )
            reg5 = ToolRegistry()
            reg5.register(CalculatorTool())
            g5 = build_orchestration_graph(
                provider=p5,
                calculator=CalculatorTool(),
                checkpointer=checkpointer,
                hitl_policy=policy,
                tool_registry=reg5,
            )
            records.append(
                await _measure_workflow(
                    case_name="workflow_5_multi_specialist",
                    config=config,
                    graph=g5,
                    provider=p5,
                    task="Research requirements, compute sizing, and draft implementation.",
                    single_agent_baseline_p50=single_agent_p50,
                    expected_nodes=["supervisor", "research", "data", "code", "final"],
                    tool_calls_expected=1,
                    execution_mode=mode,
                )
            )
        finally:
            await mcp_service.shutdown()
            release_chroma_handles(vector_store)

    return records
