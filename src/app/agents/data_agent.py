"""Data agent handling calculations, quantitative evaluation, and analytical processing."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Optional

from src.app.agents.base import AgentResult, BaseSpecializedAgent
from src.app.core.logging import get_logger
from src.app.llm.base import LLMProvider
from src.app.tools.calculator import CalculatorTool

if TYPE_CHECKING:
    from src.app.orchestration.state import OrchestrationState

logger = get_logger(__name__)

DATA_SYSTEM_PROMPT = """You are a Data Analysis Agent specializing in quantitative reasoning,
mathematical analysis, and data calculations.
When performing calculations, provide clear step-by-step reasoning, intermediate
numerical results, and summary conclusions."""


class DataAgent(BaseSpecializedAgent):
    """Specialized agent for mathematical computations and data analysis."""

    name: str = "data"

    def __init__(
        self,
        provider: LLMProvider,
        calculator: Optional[CalculatorTool] = None,
        registry: Optional[Any] = None,
    ):
        self.provider = provider
        self.calculator = calculator or CalculatorTool()
        from src.app.tools.registry import ToolRegistry

        self.registry = registry or ToolRegistry()
        if self.calculator.name not in self.registry:
            self.registry.register(self.calculator)

    async def run(self, task: str, state: OrchestrationState) -> AgentResult:
        """Execute mathematical and analytical processing for the task."""
        logger.info("DataAgent executing analytical processing for: '%s'", task[:80])

        prior_results = state.get("agent_results", {})
        prior_context = ""
        if prior_results:
            prior_context = "\nPrior Agent Context:\n" + "\n".join(
                f"- {k}: {v[:250]}" for k, v in prior_results.items()
            )

        user_content = (
            f"Analytical Task: {task}\n{prior_context}\n\n"
            "Please analyze the data and calculate necessary values."
        )

        messages = [
            {"role": "system", "content": DATA_SYSTEM_PROMPT},
            {"role": "user", "content": user_content},
        ]

        try:
            tools = (
                self.registry.get_schemas()
                if self.registry and self.registry.list_tools()
                else [self.calculator.to_openai_schema()]
            )
            response = await self.provider.generate(
                messages=messages,
                tools=tools if tools else None,
            )

            # Execute any requested tool calls (calculator, knowledge_search, MCP, etc.)
            calc_summary = []
            other_tool_summary = []
            if response.tool_calls:
                context = state.get("tool_execution_context")
                for tc in response.tool_calls:
                    t_res = await self.registry.execute(
                        tc.name,
                        tc.arguments,
                        context=context,
                    )
                    if tc.name == "calculator":
                        val = (
                            t_res.data.get("result") if isinstance(t_res.data, dict) else t_res.data
                        )
                        outcome = val if t_res.success else t_res.error
                        calc_summary.append(
                            f"Evaluated {tc.arguments.get('expression')}: {outcome}"
                        )
                    else:
                        outcome = t_res.data if t_res.success else t_res.error
                        other_tool_summary.append(f"Tool {tc.name}: {outcome}")

            output_parts = []
            if calc_summary:
                output_parts.append("Calculations:\n" + "\n".join(calc_summary))
            if other_tool_summary:
                output_parts.append("Tool outputs:\n" + "\n".join(other_tool_summary))
            if response.content:
                output_parts.append(response.content)

            final_text = "\n\n".join(output_parts) if output_parts else "Data analysis completed."
            return AgentResult(
                agent=self.name,
                status="success",
                result=final_text,
                metadata={
                    "calculations_performed": len(calc_summary),
                    "tool_calls_executed": len(calc_summary) + len(other_tool_summary),
                },
            )
        except Exception as e:
            logger.error("DataAgent encountered error: %s", str(e))
            return AgentResult(
                agent=self.name,
                status="error",
                result=f"Data analysis error: {str(e)}",
            )
