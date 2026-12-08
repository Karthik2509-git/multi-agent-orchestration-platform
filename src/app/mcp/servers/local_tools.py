"""Local in-process MCP server implementation exposing safe demonstration tools."""

import ast

from mcp.server.mcpserver import MCPServer

from src.app.core.logging import get_logger
from src.app.tools.calculator import CalculatorTool

logger = get_logger(__name__)

_SHARED_CALCULATOR = CalculatorTool()


def evaluate_safe_expression(expression: str) -> float | int:
    """Safely parse and evaluate an arithmetic expression via bounded AST rules."""
    clean_expr = expression.strip()
    if not clean_expr:
        raise ValueError("Expression cannot be empty")
    if len(clean_expr) > 300:
        raise ValueError("Expression exceeds maximum character length of 300")

    parsed_tree = ast.parse(clean_expr, mode="eval")
    result = _SHARED_CALCULATOR._eval_node(parsed_tree)

    if isinstance(result, float) and result.is_integer():
        return int(result)
    return result


def create_local_mcp_server(name: str = "local") -> MCPServer:
    """Construct an in-process MCPServer instance configured with safe tools."""
    server = MCPServer(name)

    @server.tool(
        name="calculator",
        description=(
            "Safely evaluate arithmetic mathematical expressions (e.g. '100 * 4 + 25'). "
            "Supports addition (+), subtraction (-), multiplication (*), division (/), "
            "modulo (%), and exponentiation (**)."
        ),
    )
    def calculator(expression: str) -> str:
        """Safely evaluate arithmetic expression without eval/exec."""
        try:
            val = evaluate_safe_expression(expression)
            return str(val)
        except Exception as e:
            return f"Error evaluating expression: {str(e)}"

    @server.tool(
        name="text_stats",
        description=(
            "Calculate quantitative text statistics for a given string, including "
            "character count, word count, and line count."
        ),
    )
    def text_stats(text: str) -> str:
        """Calculate text metrics."""
        chars = len(text)
        words = len(text.split())
        lines = len(text.splitlines()) if text else 0
        return (
            f"Characters: {chars}, Words: {words}, Lines: {lines}, Non-whitespace: "
            f"{len(''.join(text.split()))}"
        )

    logger.debug("Created local MCPServer '%s' with registered tools", name)
    return server
