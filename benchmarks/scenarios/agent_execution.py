"""Scenario A: Individual agent & component latency benchmarks."""

from __future__ import annotations

from typing import Any, Dict, List

from benchmarks.config.loader import BenchmarkConfig
from benchmarks.reporting.metrics import ScenarioBenchmarkRecord
from benchmarks.scenarios.common import create_benchmark_provider, run_timed_case
from src.app.agents.code_agent import CodeAgent
from src.app.agents.data_agent import DataAgent
from src.app.agents.final_agent import FinalAgent
from src.app.agents.research_agent import ResearchAgent
from src.app.agents.supervisor import SupervisorAgent
from src.app.agents.tool_calling_agent import ToolCallingAgent
from src.app.models.schemas.llm import LLMResponse, ToolCall
from src.app.orchestration.state import OrchestrationState
from src.app.tools.calculator import CalculatorTool
from src.app.tools.execution_context import ToolExecutionContext
from src.app.tools.registry import ToolRegistry


def _make_base_state(task: str, agent_results: Dict[str, str] | None = None) -> OrchestrationState:
    return {
        "task": task,
        "next_agent": "",
        "agent_results": agent_results or {},
        "step_count": 0,
        "final_response": "",
        "requires_human_review": False,
        "human_approved": None,
        "metadata": {},
        "messages": [],
    }


async def run_agent_execution_benchmarks(config: BenchmarkConfig) -> List[ScenarioBenchmarkRecord]:
    """Benchmark Supervisor, Research, Data, Code, Final, and ToolCallingAgent individually."""
    records: List[ScenarioBenchmarkRecord] = []
    mode = "mock-llm" if config.provider == "mock" else f"live-{config.provider}"

    # 1. SupervisorAgent routing decision
    sup_provider = create_benchmark_provider(
        config,
        handler=lambda msgs, tools: LLMResponse(
            content='{"next_agent": "research", "reasoning": "benchmark routing"}',
            model="mock-bench",
            finish_reason="stop",
        ),
    )
    supervisor = SupervisorAgent(provider=sup_provider)
    sup_state = _make_base_state("Research cloud deployment architecture options.")

    async def _run_supervisor() -> bool:
        dec = await supervisor.decide_route(sup_state)
        return dec.next_agent == "research"

    records.append(
        await run_timed_case(
            scenario="agent_execution",
            case_name="supervisor_routing",
            category="agent",
            execution_mode=mode,
            iterations=config.iterations,
            warmup_iterations=config.warmup_iterations,
            fn=_run_supervisor,
            provider=sup_provider,
            extra_metadata={"tool_calls": 0},
        )
    )

    # 2. ResearchAgent
    res_provider = create_benchmark_provider(
        config,
        handler=lambda msgs, tools: LLMResponse(
            content="Structured benchmark research findings.",
            model="mock-bench",
            finish_reason="stop",
        ),
    )
    research = ResearchAgent(provider=res_provider)
    res_state = _make_base_state("Analyze API gateway caching tradeoffs.")

    async def _run_research() -> bool:
        out = await research.run(res_state["task"], res_state)
        return out.status == "success"

    records.append(
        await run_timed_case(
            scenario="agent_execution",
            case_name="research_agent",
            category="agent",
            execution_mode=mode,
            iterations=config.iterations,
            warmup_iterations=config.warmup_iterations,
            fn=_run_research,
            provider=res_provider,
            extra_metadata={"tool_calls": 0},
        )
    )

    # 3. DataAgent with CalculatorTool call
    def _data_handler(msgs: List[Dict[str, Any]], tools: Any) -> LLMResponse:
        if any(m.get("role") == "tool" for m in msgs):
            return LLMResponse(
                content="Computed value is 360.", model="mock-bench", finish_reason="stop"
            )
        return LLMResponse(
            content=None,
            tool_calls=[
                ToolCall(id="call_calc_1", name="calculator", arguments={"expression": "24 * 15"})
            ],
            model="mock-bench",
            finish_reason="tool_calls",
        )

    data_provider = create_benchmark_provider(config, handler=_data_handler)
    data_agent = DataAgent(provider=data_provider, calculator=CalculatorTool())
    data_state = _make_base_state("Compute 24 * 15 for capacity estimate.")

    async def _run_data() -> bool:
        out = await data_agent.run(data_state["task"], data_state)
        return out.status == "success"

    records.append(
        await run_timed_case(
            scenario="agent_execution",
            case_name="data_agent_with_calculator",
            category="agent",
            execution_mode=mode,
            iterations=config.iterations,
            warmup_iterations=config.warmup_iterations,
            fn=_run_data,
            provider=data_provider,
            extra_metadata={"tool_calls": 1},
        )
    )

    # 4. CodeAgent
    code_provider = create_benchmark_provider(
        config,
        handler=lambda msgs, tools: LLMResponse(
            content="def backoff(attempt: int) -> float: return min(8.0, 0.5 * (2 ** attempt))",
            model="mock-bench",
            finish_reason="stop",
        ),
    )
    code_agent = CodeAgent(provider=code_provider)
    code_state = _make_base_state("Design exponential backoff helper function.")

    async def _run_code() -> bool:
        out = await code_agent.run(code_state["task"], code_state)
        return out.status == "success"

    records.append(
        await run_timed_case(
            scenario="agent_execution",
            case_name="code_agent",
            category="agent",
            execution_mode=mode,
            iterations=config.iterations,
            warmup_iterations=config.warmup_iterations,
            fn=_run_code,
            provider=code_provider,
            extra_metadata={"tool_calls": 0},
        )
    )

    # 5. FinalAgent
    final_provider = create_benchmark_provider(
        config,
        handler=lambda msgs, tools: LLMResponse(
            content="Synthesized benchmark executive answer.",
            model="mock-bench",
            finish_reason="stop",
        ),
    )
    final_agent = FinalAgent(provider=final_provider)
    final_state = _make_base_state(
        "Summarize capacity analysis",
        agent_results={"research": "Gateway supports 500 RPS", "data": "24 * 15 = 360"},
    )

    async def _run_final() -> bool:
        out = await final_agent.run(final_state["task"], final_state)
        return out.status == "success"

    records.append(
        await run_timed_case(
            scenario="agent_execution",
            case_name="final_agent",
            category="agent",
            execution_mode=mode,
            iterations=config.iterations,
            warmup_iterations=config.warmup_iterations,
            fn=_run_final,
            provider=final_provider,
            extra_metadata={"tool_calls": 0},
        )
    )

    # 6. Standalone single-agent ToolCallingAgent loop (1 tool call + synthesis)
    def _tc_handler(msgs: List[Dict[str, Any]], tools: Any) -> LLMResponse:
        if any(m.get("role") == "tool" for m in msgs):
            return LLMResponse(content="Result is 144.", model="mock-bench", finish_reason="stop")
        return LLMResponse(
            content=None,
            tool_calls=[
                ToolCall(id="call_tc_1", name="calculator", arguments={"expression": "12 * 12"})
            ],
            model="mock-bench",
            finish_reason="tool_calls",
        )

    tc_provider = create_benchmark_provider(config, handler=_tc_handler)
    tc_registry = ToolRegistry()
    tc_registry.register(CalculatorTool())
    tc_agent = ToolCallingAgent(provider=tc_provider, registry=tc_registry, max_iterations=4)

    async def _run_tool_calling() -> bool:
        ctx = ToolExecutionContext(max_tool_calls=5)
        resp = await tc_agent.run("Calculate 12 * 12", context=ctx)
        return "144" in resp.answer and len(resp.tool_calls) == 1

    records.append(
        await run_timed_case(
            scenario="agent_execution",
            case_name="tool_calling_agent",
            category="agent",
            execution_mode=mode,
            iterations=config.iterations,
            warmup_iterations=config.warmup_iterations,
            fn=_run_tool_calling,
            provider=tc_provider,
            extra_metadata={"tool_calls": 1},
        )
    )

    return records
