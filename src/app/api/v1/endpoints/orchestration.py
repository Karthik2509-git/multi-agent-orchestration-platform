"""Multi-agent orchestration API endpoints."""

from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, status

from src.app.auth import (
    AuthenticatedUser,
    Permission,
    get_ownership_service,
    require_permission,
    verify_resource_access,
)
from src.app.core.config import Settings, get_settings
from src.app.core.logging import get_logger
from src.app.models.schemas.orchestration import (
    OrchestrationRunRequest,
    OrchestrationRunResponse,
)
from src.app.replay.models import ReplayRequest, ReplayResult
from src.app.services.orchestration_service import run_orchestrated_task

logger = get_logger(__name__)

router = APIRouter()


@router.post(
    "/run",
    response_model=OrchestrationRunResponse,
    status_code=status.HTTP_200_OK,
    description=(
        "Execute a task orchestrated across specialized agents (research, data, code) "
        "managed by a supervisor in LangGraph."
    ),
)
async def run_orchestration(
    request: OrchestrationRunRequest,
    current_user: AuthenticatedUser = Depends(require_permission(Permission.ORCHESTRATION_RUN)),
    settings: Settings = Depends(get_settings),
) -> OrchestrationRunResponse:
    """Execute a task using the multi-agent supervisor graph."""
    logger.info(
        "Received orchestration request from user '%s': '%s'",
        current_user.user_id,
        request.task[:80],
    )

    ownership = get_ownership_service()
    active_thread_id = request.thread_id or str(uuid4())
    existing_owner = await ownership.get_owner("thread", active_thread_id, settings=settings)
    if existing_owner is not None:
        verify_resource_access(
            current_user,
            existing_owner.owner_id,
            existing_owner.tenant_id,
            resource_label="execution thread",
        )
    else:
        await ownership.register_owner(
            "thread",
            active_thread_id,
            owner_id=current_user.user_id,
            tenant_id=current_user.tenant_id,
            settings=settings,
        )

    try:
        response = await run_orchestrated_task(
            task=request.task,
            settings=settings,
            thread_id=active_thread_id,
            scope_id=request.scope_id,
            require_human_review=request.require_human_review,
            extra_metadata={
                "owner_id": current_user.user_id,
                "tenant_id": current_user.tenant_id,
                "is_admin": current_user.is_admin,
                "auth_method": current_user.auth_method,
            },
            user_permissions=[p.value for p in current_user.permissions],
            enforce_permissions=True,
        )
        return response
    except ValueError as val_err:
        logger.warning(
            "Configuration or validation error during orchestration: %s",
            str(val_err),
        )
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(val_err),
        )
    except Exception as exc:
        logger.exception("Internal error during orchestration run: %s", str(exc))
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Orchestration failed due to an internal server error.",
        )


@router.post(
    "/replay",
    response_model=ReplayResult,
    status_code=status.HTTP_200_OK,
    description=(
        "Developer execution fork / replay endpoint creating a new execution fork "
        "from an existing checkpoint with explicitly applied modifications."
    ),
)
async def replay_orchestration(
    request: ReplayRequest,
    current_user: AuthenticatedUser = Depends(require_permission(Permission.ORCHESTRATION_REPLAY)),
    settings: Settings = Depends(get_settings),
) -> ReplayResult:
    """Fork and replay an existing execution with validated modifications."""
    from src.app.replay.service import get_replay_service

    logger.info(
        "Received execution replay request from user '%s' for thread '%s'",
        current_user.user_id,
        request.source_thread_id,
    )

    ownership = get_ownership_service()
    existing_owner = await ownership.get_owner(
        "thread", request.source_thread_id, settings=settings
    )
    if existing_owner is not None:
        verify_resource_access(
            current_user,
            existing_owner.owner_id,
            existing_owner.tenant_id,
            resource_label="source execution thread",
        )
    elif not current_user.is_admin:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Forbidden: you do not own this source execution thread.",
        )

    service = get_replay_service(settings)
    result = await service.fork_and_replay(
        source_thread_id=request.source_thread_id,
        modifications=request.modifications,
        user_permissions=[p.value for p in current_user.permissions],
        enforce_permissions=True,
        extra_metadata={
            "owner_id": current_user.user_id,
            "tenant_id": current_user.tenant_id,
            "is_admin": current_user.is_admin,
            "auth_method": current_user.auth_method,
        },
    )
    if not result.success and result.error_category == "source_not_found":
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=result.error or "Source execution thread not found.",
        )
    if result.replay_thread_id:
        await ownership.register_owner(
            "thread",
            result.replay_thread_id,
            owner_id=current_user.user_id,
            tenant_id=current_user.tenant_id,
            settings=settings,
        )
    return result
