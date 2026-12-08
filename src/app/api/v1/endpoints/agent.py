"""Agent API endpoints."""

from fastapi import APIRouter, Depends, HTTPException, status

from src.app.auth import AuthenticatedUser, Permission, require_permission
from src.app.core.config import Settings, get_settings
from src.app.core.logging import get_logger
from src.app.models.schemas.agent import AgentRunRequest, AgentRunResponse
from src.app.services.agent_service import run_agent_task

logger = get_logger(__name__)

router = APIRouter()


@router.post(
    "/run",
    response_model=AgentRunResponse,
    status_code=status.HTTP_200_OK,
    summary="Run AI Agent",
    description="Execute an autonomous task with dynamic tool calling (Calculator, Safe HTTP GET).",
)
async def run_agent(
    request: AgentRunRequest,
    current_user: AuthenticatedUser = Depends(require_permission(Permission.AGENT_RUN)),
    settings: Settings = Depends(get_settings),
) -> AgentRunResponse:
    """Execute a task using the ToolCallingAgent."""
    logger.info(
        "Received agent run request from user '%s': '%s'", current_user.user_id, request.task[:80]
    )

    try:
        resource_filter: dict[str, str] = {}
        if current_user.auth_method != "dev":
            resource_filter["tenant_id"] = current_user.tenant_id
        if not current_user.is_admin:
            resource_filter["owner_id"] = current_user.user_id

        response = await run_agent_task(
            task=request.task,
            settings=settings,
            user_permissions=[p.value for p in current_user.permissions],
            enforce_permissions=True,
            resource_filter=resource_filter or None,
        )
        return response
    except ValueError as val_err:
        logger.warning("Configuration or validation error during agent run: %s", str(val_err))
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(val_err),
        )
    except Exception as exc:
        logger.exception("Internal failure during agent run: %s", str(exc))
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Agent execution failed due to an internal server error.",
        )
