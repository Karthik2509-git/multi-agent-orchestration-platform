"""Health service providing shared health and readiness check logic."""

import asyncio
import tempfile
from pathlib import Path
from typing import Dict, Optional, Tuple

from src.app.core.config import Settings
from src.app.core.logging import get_logger
from src.app.models.schemas.health import HealthResponse

logger = get_logger(__name__)


def get_health_status(settings: Settings) -> HealthResponse:
    """Generate system health check response based on application settings."""
    return HealthResponse(
        status="healthy",
        app_name=settings.app_name,
        version=settings.app_version,
        environment=settings.app_env,
    )


def _check_directory_writable(directory: str) -> bool:
    """Verify a persistence directory exists (or can be created) and supports writes."""
    target = Path(directory).resolve()
    target.mkdir(parents=True, exist_ok=True)
    if not target.is_dir():
        return False
    with tempfile.NamedTemporaryFile(dir=target, prefix=".health_", delete=True):
        pass
    return True


async def check_chroma_readiness(persist_directory: Optional[str]) -> bool:
    """Check whether a configured ChromaDB persistence path is usable."""
    if not persist_directory:
        return True
    try:
        return await asyncio.to_thread(_check_directory_writable, persist_directory)
    except Exception as exc:
        logger.warning(
            "Chroma persistence readiness check failed for '%s': %s", persist_directory, exc
        )
        return False


def _check_llm_provider_status(settings: Settings) -> Tuple[bool, str]:
    """Verify active LLM provider configuration and key presence."""
    provider = settings.llm_provider.strip().lower()
    if provider == "mock":
        return True, "ready (mock)"

    key_map = {
        "openrouter": settings.openrouter_api_key,
        "gemini": settings.gemini_api_key or settings.google_api_key,
        "groq": settings.groq_api_key,
        "openai": settings.openai_api_key,
    }
    configured = bool(key_map.get(provider, ""))
    if configured:
        return True, f"configured ({provider})"

    # Outside production, unit/local checks may probe readiness without external LLM keys.
    is_prod = settings.app_env.strip().lower() == "production"
    return (not is_prod), f"unconfigured ({provider})"


def _check_mcp_status(settings: Settings) -> Tuple[bool, str]:
    """Evaluate MCP subsystem initialization and server connectivity when enabled."""
    if not settings.mcp_enabled:
        return True, "disabled"

    from src.app.services.mcp_service import get_mcp_service

    mcp_service = get_mcp_service(settings)
    health_info = mcp_service.get_health()
    if not getattr(mcp_service, "_is_initialized", False) or not health_info.servers:
        return False, "uninitialized"

    statuses = list(health_info.servers.values())
    if all(s == "connected" for s in statuses):
        return True, "connected"
    if any(s == "connected" for s in statuses):
        return False, "degraded"
    return False, "disconnected"


async def get_readiness_status(settings: Settings) -> Tuple[bool, HealthResponse]:
    """Check application readiness including required runtime dependencies."""
    dependencies: Dict[str, str] = {}
    pg_ready = True
    rag_ready = True
    memory_ready = True

    if settings.checkpoint_backend == "postgres":
        from src.app.memory.working_memory import check_postgres_readiness

        pg_ready = await check_postgres_readiness(settings=settings)
        dependencies["checkpointer"] = "connected" if pg_ready else "disconnected"
    else:
        dependencies["checkpointer"] = "in_memory"

    if settings.rag_enabled:
        if settings.rag_persist_directory:
            rag_ready = await check_chroma_readiness(settings.rag_persist_directory)
            dependencies["vector_store"] = "ready" if rag_ready else "unhealthy"
        else:
            dependencies["vector_store"] = "ephemeral"
    else:
        dependencies["vector_store"] = "disabled"

    if settings.memory_enabled:
        if settings.memory_persist_directory:
            memory_ready = await check_chroma_readiness(settings.memory_persist_directory)
            dependencies["memory_store"] = "ready" if memory_ready else "unhealthy"
        else:
            dependencies["memory_store"] = "ephemeral"
    else:
        dependencies["memory_store"] = "disabled"

    llm_ready, llm_status = _check_llm_provider_status(settings)
    dependencies["llm_provider"] = llm_status

    mcp_ready, mcp_status = _check_mcp_status(settings)
    dependencies["mcp"] = mcp_status

    # Redis is provisioned in Compose for optional future workers/caching; non-critical today
    dependencies["redis"] = "non_critical"

    is_ready = pg_ready and rag_ready and memory_ready and llm_ready and mcp_ready
    status_str = "healthy" if is_ready else "unhealthy"

    response = HealthResponse(
        status=status_str,
        app_name=settings.app_name,
        version=settings.app_version,
        environment=settings.app_env,
        dependencies=dependencies,
    )
    return is_ready, response
