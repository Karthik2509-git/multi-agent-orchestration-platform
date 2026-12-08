"""Research agent analyzing information and optionally fetching permitted URLs."""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, Any, Optional

from src.app.agents.base import AgentResult, BaseSpecializedAgent
from src.app.core.logging import get_logger
from src.app.llm.base import LLMProvider
from src.app.tools.http_tool import SafeHTTPGetTool

if TYPE_CHECKING:
    from src.app.orchestration.state import OrchestrationState

logger = get_logger(__name__)

RESEARCH_SYSTEM_PROMPT = """You are a Research Agent specializing in analyzing information,
examining source material, and synthesizing research findings.
Provide a thorough, objective, and structured summary of your research findings
relevant to the user task.
If source data or documentation was retrieved, extract key facts, implications, and findings."""


class ResearchAgent(BaseSpecializedAgent):
    """Specialized agent for information analysis and permitted URL retrieval."""

    name: str = "research"

    def __init__(
        self,
        provider: LLMProvider,
        http_tool: Optional[SafeHTTPGetTool] = None,
        registry: Optional[Any] = None,
    ):
        self.provider = provider
        self.http_tool = http_tool
        from src.app.tools.registry import ToolRegistry

        self.registry = registry or ToolRegistry()
        if self.http_tool and self.http_tool.name not in self.registry:
            self.registry.register(self.http_tool)

    async def run(self, task: str, state: OrchestrationState) -> AgentResult:
        """Execute research task, optionally querying permitted URLs if mentioned."""
        logger.info("ResearchAgent starting research on task: '%s'", task[:80])
        retrieved_content: Optional[str] = None
        retrieved_url: Optional[str] = None

        # Check if the task explicitly provides an HTTP or HTTPS URL to inspect
        url_match = re.search(r"https?://[^\s\"'>]+", task)
        if url_match and self.http_tool:
            url_to_fetch = url_match.group(0)
            logger.info("ResearchAgent detected URL to inspect: %s", url_to_fetch)
            context = state.get("tool_execution_context")
            tool_res = await self.registry.execute(
                self.http_tool.name,
                {"url": url_to_fetch},
                context=context,
            )
            if tool_res.success and isinstance(tool_res.data, dict):
                retrieved_url = url_to_fetch
                retrieved_content = tool_res.data.get("content", "")
            else:
                logger.warning(
                    "ResearchAgent failed to fetch URL %s: %s",
                    url_to_fetch,
                    tool_res.error,
                )

        # Formulate synthesis prompt for the LLM
        prior_findings = state.get("agent_results", {})
        context_parts = [f"Task: {task}"]
        if prior_findings:
            context_parts.append(
                "Prior Findings from Other Agents: "
                + " | ".join(f"{k}: {v[:200]}" for k, v in prior_findings.items())
            )
        if retrieved_content:
            context_parts.append(
                f"Retrieved Document Content (from {retrieved_url}):\n{retrieved_content[:2000]}"
            )

        user_content = "\n\n".join(context_parts)
        messages = [
            {"role": "system", "content": RESEARCH_SYSTEM_PROMPT},
            {"role": "user", "content": user_content},
        ]

        try:
            tools = (
                self.registry.get_schemas()
                if self.registry and self.registry.list_tools()
                else None
            )
            response = await self.provider.generate(
                messages=messages,
                tools=tools if tools else None,
            )

            tool_outputs = []
            if response.tool_calls:
                context = state.get("tool_execution_context")
                for tc in response.tool_calls:
                    t_res = await self.registry.execute(
                        tc.name,
                        tc.arguments,
                        context=context,
                    )
                    outcome = t_res.data if t_res.success else t_res.error
                    tool_outputs.append(f"Tool {tc.name}: {outcome}")

            output_parts = []
            if tool_outputs:
                output_parts.append("Tool outputs:\n" + "\n".join(tool_outputs))
            if response.content:
                output_parts.append(response.content)

            result_text = (
                "\n\n".join(output_parts)
                if output_parts
                else "Research agent completed analysis with no text output."
            )
            meta: dict[str, Any] = {}
            if retrieved_url:
                meta["url_inspected"] = retrieved_url
            if tool_outputs:
                meta["tool_calls_executed"] = len(tool_outputs)
            return AgentResult(
                agent=self.name,
                status="success",
                result=result_text,
                metadata=meta,
            )
        except Exception as e:
            logger.error("ResearchAgent encountered error: %s", str(e))
            return AgentResult(
                agent=self.name,
                status="error",
                result=f"Research agent encountered error: {str(e)}",
            )
