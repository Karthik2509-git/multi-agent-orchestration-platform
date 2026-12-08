"""Service coordinating multi-agent orchestration execution with Memory and HITL."""

import asyncio
import time
from typing import Any, Dict, List, Optional
from uuid import uuid4

from langgraph.checkpoint.base import BaseCheckpointSaver

from src.app.core.config import Settings
from src.app.core.logging import (
    get_execution_id,
    get_logger,
    reset_execution_id,
    set_execution_id,
)
from src.app.hitl.policies import EscalationPolicy
from src.app.llm.base import LLMProvider
from src.app.llm.factory import get_llm_provider
from src.app.memory.service import MemoryService, get_memory_service
from src.app.memory.working_memory import get_checkpointer
from src.app.models.schemas.orchestration import OrchestrationRunResponse
from src.app.observability import (
    record_orchestration_duration,
    record_orchestration_failure,
    record_orchestration_request,
    record_span_error,
    set_span_attributes,
    trace_span,
)
from src.app.orchestration.graph import build_orchestration_graph
from src.app.orchestration.state import OrchestrationState
from src.app.tools.calculator import CalculatorTool
from src.app.tools.http_tool import SafeHTTPGetTool

logger = get_logger(__name__)


async def run_orchestrated_task(
    task: str,
    settings: Settings,
    thread_id: Optional[str] = None,
    scope_id: str = "default",
    require_human_review: bool = False,
    provider: Optional[LLMProvider] = None,
    http_tool: Optional[SafeHTTPGetTool] = None,
    calculator: Optional[CalculatorTool] = None,
    checkpointer: Optional[BaseCheckpointSaver] = None,
    memory_service: Optional[MemoryService] = None,
    hitl_policy: Optional[EscalationPolicy] = None,
    extra_metadata: Optional[Dict[str, Any]] = None,
    tool_context: Optional[Any] = None,
    tool_registry: Optional[Any] = None,
    user_permissions: Optional[List[str]] = None,
    enforce_permissions: bool = False,
) -> OrchestrationRunResponse:
    """Coordinate end-to-end multi-agent orchestration for a given task with Memory and HITL."""
    active_thread_id = thread_id or str(uuid4())

    if provider is None:
        provider = get_llm_provider(settings)

    if http_tool is None:
        http_tool = SafeHTTPGetTool(
            allowed_domains=settings.allowed_http_domains,
            timeout=settings.tool_http_timeout,
            max_size_bytes=settings.tool_http_max_size_bytes,
        )

    if calculator is None:
        calculator = CalculatorTool()

    if checkpointer is None:
        checkpointer = await get_checkpointer(settings)

    if memory_service is None and settings.memory_enabled:
        memory_service = get_memory_service(settings)

    if hitl_policy is None:
        hitl_policy = EscalationPolicy(
            confidence_threshold=settings.hitl_confidence_threshold,
            max_retries=settings.hitl_max_specialist_retries,
            enabled=settings.hitl_enabled,
        )

    if tool_registry is None:
        from src.app.services.agent_service import build_default_tool_registry

        tool_registry = build_default_tool_registry(settings)
        tool_registry.register(http_tool)
        tool_registry.register(calculator)

    graph = build_orchestration_graph(
        provider=provider,
        http_tool=http_tool,
        calculator=calculator,
        checkpointer=checkpointer,
        memory_service=memory_service,
        hitl_policy=hitl_policy,
        tool_registry=tool_registry,
    )

    active_execution_id = (
        str(extra_metadata["execution_id"])
        if extra_metadata and extra_metadata.get("execution_id")
        else (get_execution_id() or str(uuid4()))
    )
    metadata: Dict[str, Any] = {
        "scope_id": scope_id,
        "require_human_review": require_human_review,
        "execution_id": active_execution_id,
    }
    if extra_metadata:
        metadata.update(extra_metadata)

    from src.app.tools.execution_context import ToolExecutionContext

    resource_filter: Dict[str, Any] = {}
    if metadata.get("auth_method") not in (None, "dev") and metadata.get("tenant_id"):
        resource_filter["tenant_id"] = str(metadata["tenant_id"])
    if not bool(metadata.get("is_admin", True)) and metadata.get("owner_id"):
        resource_filter["owner_id"] = str(metadata["owner_id"])

    active_tool_context = tool_context or ToolExecutionContext(
        max_tool_calls=settings.max_tool_calls_per_run,
        consecutive_failure_threshold=settings.tool_failure_disable_threshold,
        enforce_permissions=enforce_permissions,
        user_permissions=list(user_permissions or []),
        resource_filter=resource_filter,
    )

    initial_state: OrchestrationState = {
        "task": task,
        "messages": [{"role": "user", "content": task}],
        "next_agent": "",
        "agent_results": {},
        "agents_used": [],
        "step_count": 0,
        "final_answer": "",
        "status": "pending",
        "metadata": metadata,
        "memories_used": [],
        "tool_execution_context": active_tool_context,
    }

    config = {"configurable": {"thread_id": active_thread_id}}
    start_time = time.perf_counter()
    logger.info(
        "Starting multi-agent orchestration for thread '%s' (task: '%s')",
        active_thread_id,
        task[:80],
    )

    initial_attrs = {
        "thread_id": active_thread_id,
        "execution_id": active_execution_id,
        "task_chars": len(task),
        "scope_id": scope_id,
        "require_human_review": require_human_review,
    }

    exec_token = set_execution_id(active_execution_id)
    try:
        async with trace_span("orchestration.run", attributes=initial_attrs) as span:
            try:
                final_state = await graph.ainvoke(initial_state, config=config)
                execution_time = round(time.perf_counter() - start_time, 3)

                # Inspect if execution was paused by an interrupt
                snapshot = await graph.aget_state(config)
                is_interrupted = False
                pending_approval_payload = None

                if snapshot and getattr(snapshot, "tasks", None):
                    for t in snapshot.tasks:
                        if hasattr(t, "interrupts") and t.interrupts:
                            is_interrupted = True
                            first_int = t.interrupts[0]
                            pending_approval_payload = (
                                first_int.value if hasattr(first_int, "value") else first_int
                            )
                            break

                if (
                    not is_interrupted
                    and isinstance(final_state, dict)
                    and "__interrupt__" in final_state
                ):
                    interrupts = final_state["__interrupt__"]
                    if interrupts:
                        is_interrupted = True
                        first_int = interrupts[0]
                        pending_approval_payload = (
                            first_int.value if hasattr(first_int, "value") else first_int
                        )

                if is_interrupted:
                    logger.info(
                        "Workflow paused on thread '%s' awaiting human review.", active_thread_id
                    )
                    agents_used_interrupted = (
                        final_state.get("agents_used", []) if isinstance(final_state, dict) else []
                    )
                    set_span_attributes(
                        span,
                        {
                            "status": "interrupted",
                            "agents_used": agents_used_interrupted,
                            "execution_time_seconds": execution_time,
                        },
                    )
                    record_orchestration_request(status="interrupted")
                    record_orchestration_duration(
                        duration_seconds=execution_time, status="interrupted"
                    )
                    return OrchestrationRunResponse(
                        task=task,
                        answer="Execution paused awaiting human review.",
                        thread_id=active_thread_id,
                        agents_used=agents_used_interrupted,
                        status="interrupted",
                        execution_time_seconds=execution_time,
                        memories_used=(
                            final_state.get("memories_used", [])
                            if isinstance(final_state, dict)
                            else []
                        ),
                        pending_approval=pending_approval_payload,
                        metadata=metadata,
                    )

                answer_text = (
                    final_state.get("final_answer")
                    if isinstance(final_state, dict) and final_state.get("final_answer")
                    else "No answer produced."
                )
                status_text = (
                    final_state.get("status", "completed")
                    if isinstance(final_state, dict)
                    else "completed"
                )
                agents_used_list = (
                    final_state.get("agents_used", []) if isinstance(final_state, dict) else []
                )
                memories_used_list = (
                    final_state.get("memories_used", []) if isinstance(final_state, dict) else []
                )
                step_count_val = (
                    final_state.get("step_count", 0) if isinstance(final_state, dict) else 0
                )

                set_span_attributes(
                    span,
                    {
                        "status": status_text,
                        "agents_used": agents_used_list,
                        "step_count": step_count_val,
                        "answer_chars": len(answer_text),
                        "execution_time_seconds": execution_time,
                    },
                )

                req_status = "completed" if status_text in ("completed", "success") else "error"
                record_orchestration_request(status=req_status)
                record_orchestration_duration(duration_seconds=execution_time, status=req_status)
                if req_status == "error":
                    record_orchestration_failure("other")

                logger.info(
                    "Orchestration completed in %.2fs with status '%s'. Agents used: %s",
                    execution_time,
                    status_text,
                    agents_used_list,
                )

                return OrchestrationRunResponse(
                    task=task,
                    answer=answer_text,
                    thread_id=active_thread_id,
                    agents_used=agents_used_list,
                    status=status_text,
                    execution_time_seconds=execution_time,
                    memories_used=memories_used_list,
                    metadata=final_state.get("metadata")
                    if isinstance(final_state, dict)
                    else metadata,
                )
            except asyncio.CancelledError as cancel_err:
                execution_time = round(time.perf_counter() - start_time, 3)
                logger.warning(
                    "Multi-agent orchestration cancelled on thread '%s' after %.2fs",
                    active_thread_id,
                    execution_time,
                )
                set_span_attributes(
                    span,
                    {
                        "status": "cancelled",
                        "execution_time_seconds": execution_time,
                    },
                )
                record_orchestration_request(status="cancelled")
                record_orchestration_failure(cancel_err)
                record_orchestration_duration(duration_seconds=execution_time, status="cancelled")
                raise
            except Exception as e:
                execution_time = round(time.perf_counter() - start_time, 3)
                is_node_cancel = (
                    isinstance(getattr(e, "__cause__", None), asyncio.CancelledError)
                    or "cancelled" in type(e).__name__.lower()
                )
                if is_node_cancel:
                    logger.warning(
                        "Orchestration cancelled inside node on thread '%s' after %.2fs",
                        active_thread_id,
                        execution_time,
                    )
                else:
                    logger.exception(
                        "Multi-agent orchestration failed after %.2fs: %s",
                        execution_time,
                        str(e),
                    )
                record_span_error(span, e)
                span_status = "cancelled" if is_node_cancel else "error"
                set_span_attributes(
                    span,
                    {
                        "status": span_status,
                        "cancelled": is_node_cancel,
                        "execution_time_seconds": execution_time,
                    },
                )
                record_orchestration_request(status=span_status)
                record_orchestration_failure(e)
                record_orchestration_duration(duration_seconds=execution_time, status=span_status)
                return OrchestrationRunResponse(
                    task=task,
                    answer="Orchestration was cancelled."
                    if is_node_cancel
                    else "Orchestration failed due to an internal execution error.",
                    thread_id=active_thread_id,
                    agents_used=initial_state.get("agents_used", []),
                    status=span_status,
                    execution_time_seconds=execution_time,
                    metadata={"error_type": type(e).__name__, "execution_id": active_execution_id},
                )
    finally:
        reset_execution_id(exec_token)
