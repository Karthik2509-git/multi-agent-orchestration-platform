"""FastAPI application initialization and lifespan management."""

import re
from contextlib import asynccontextmanager
from typing import AsyncGenerator
from uuid import uuid4

from fastapi import Depends, FastAPI, Request, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from opentelemetry import trace
from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor

from src.app.api.v1.api import api_v1_router
from src.app.core.config import Settings, get_settings
from src.app.core.logging import (
    get_logger,
    reset_execution_id,
    set_execution_id,
    setup_logging,
)
from src.app.memory.working_memory import close_checkpointer, init_checkpointer
from src.app.models.schemas.health import HealthResponse
from src.app.observability import (
    get_current_trace_id,
    init_telemetry,
    shutdown_telemetry,
)
from src.app.services.health import get_health_status
from src.app.services.mcp_service import get_mcp_service

_SAFE_EXECUTION_ID_RE = re.compile(r"^[A-Za-z0-9._-]{1,64}$")

logger = get_logger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None, None]:
    """Application lifespan manager for startup and shutdown events."""
    get_settings_fn = app.dependency_overrides.get(get_settings, get_settings)
    settings = get_settings_fn()
    setup_logging(log_level=settings.log_level)
    settings.validate_production_startup()
    logger.info(
        "Starting %s [version=%s, env=%s]",
        settings.app_name,
        settings.app_version,
        settings.app_env,
    )

    # Initialize telemetry subsystem
    init_telemetry(settings)

    # Initialize checkpointer pool if configured
    try:
        await init_checkpointer(settings)
    except Exception as e:
        logger.warning("Checkpointer initialization deferred or failed: %s", e)

    # Initialize MCP subsystem if enabled (and not pre-initialized by caller)
    get_mcp_fn = app.dependency_overrides.get(get_mcp_service)
    mcp_service = get_mcp_fn() if get_mcp_fn is not None else get_mcp_service(settings)
    mcp_owned_by_lifespan = False
    if settings.mcp_enabled and not getattr(mcp_service, "_is_initialized", False):
        await mcp_service.initialize()
        mcp_owned_by_lifespan = True

    yield

    # Teardown MCP subsystem only if initialized by this lifespan
    if mcp_owned_by_lifespan:
        await mcp_service.shutdown()

    # Teardown checkpointer pool
    await close_checkpointer()

    # Reset security storage & rate limiter caches
    from src.app.auth.revocation import reset_revocation_service
    from src.app.security import reset_rate_limiter, reset_security_storage

    reset_revocation_service()
    reset_rate_limiter()
    reset_security_storage()

    # Teardown telemetry subsystem
    shutdown_telemetry()

    logger.info("Shutting down %s", settings.app_name)


def create_app() -> FastAPI:
    """Create and configure an instance of the FastAPI application."""
    settings = get_settings()

    app = FastAPI(
        title=settings.app_name,
        version=settings.app_version,
        description="Production-grade Multi-Agent AI Orchestration Platform API",
        docs_url="/docs" if settings.debug or settings.app_env != "production" else None,
        redoc_url="/redoc" if settings.debug or settings.app_env != "production" else None,
        lifespan=lifespan,
    )

    # Instrument with OpenTelemetry if enabled
    if settings.telemetry_enabled:
        FastAPIInstrumentor.instrument_app(
            app,
            excluded_urls="docs,redoc,openapi.json",
        )

    # Configure CORS with explicitly configured allowed origins
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.middleware("http")
    async def bind_correlation_context(request: Request, call_next):
        incoming_exec_id = request.headers.get("X-Execution-ID", "").strip()
        exec_id = (
            incoming_exec_id if _SAFE_EXECUTION_ID_RE.match(incoming_exec_id) else str(uuid4())
        )
        token = set_execution_id(exec_id)
        current_span = trace.get_current_span()
        if current_span is not None and current_span.is_recording():
            current_span.set_attribute("execution_id", exec_id)
        rl_token = None
        rl_ctx = None
        try:
            normalized_path = request.url.path.rstrip("/") or "/"
            if normalized_path.startswith("/api/v1/") and normalized_path != "/api/v1/health":
                from src.app.security.rate_limit import (
                    get_rate_limiter,
                    init_rate_limit_context,
                )

                get_settings_fn = app.dependency_overrides.get(get_settings, get_settings)
                active_settings = get_settings_fn()
                has_creds = bool(request.headers.get("Authorization", "").strip()) or bool(
                    request.cookies.get(active_settings.auth_cookie_name, "").strip()
                )
                decision = await get_rate_limiter(active_settings).check_request(
                    request,
                    ip_shield=has_creds,
                )
                rl_ctx, rl_token = init_rate_limit_context(
                    decision,
                    ip_bucket_charged=not has_creds,
                )
                if not decision.allowed:
                    if decision.storage_error:
                        resp = JSONResponse(
                            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                            content={"detail": "Rate limiting service temporarily unavailable."},
                            headers={"Retry-After": str(decision.retry_after_seconds)},
                        )
                    else:
                        resp = JSONResponse(
                            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                            content={"detail": "Rate limit exceeded. Please retry later."},
                            headers={
                                "Retry-After": str(decision.retry_after_seconds),
                                "X-RateLimit-Limit": str(decision.limit),
                                "X-RateLimit-Remaining": "0",
                                "X-RateLimit-Reset": str(decision.reset_epoch),
                            },
                        )
                    trace_id = get_current_trace_id()
                    resp.headers["X-Execution-ID"] = exec_id
                    if trace_id:
                        resp.headers["X-Trace-ID"] = trace_id
                    return resp

            response = await call_next(request)
        finally:
            trace_id = get_current_trace_id()
            final_decision = rl_ctx.get("decision") if rl_ctx is not None else None
            if rl_token is not None:
                from src.app.security.rate_limit import reset_rate_limit_context

                reset_rate_limit_context(rl_token)
            reset_execution_id(token)
        if final_decision is not None and final_decision.limit > 0:
            response.headers.setdefault("X-RateLimit-Limit", str(final_decision.limit))
            response.headers.setdefault("X-RateLimit-Remaining", str(final_decision.remaining))
            response.headers.setdefault("X-RateLimit-Reset", str(final_decision.reset_epoch))
        response.headers["X-Execution-ID"] = exec_id
        if trace_id:
            response.headers["X-Trace-ID"] = trace_id
        return response

    # Root health endpoint (delegates to the shared health service)
    @app.get(
        "/health",
        response_model=HealthResponse,
        status_code=status.HTTP_200_OK,
        tags=["Health"],
        summary="Root Health Check",
        description="Returns basic application health and runtime status.",
    )
    async def root_health(
        current_settings: Settings = Depends(get_settings),
    ) -> HealthResponse:
        return get_health_status(current_settings)

    # Mount versioned API routes
    app.include_router(api_v1_router, prefix="/api/v1")

    return app


app = create_app()
