"""Reusable integration fixtures and helpers for API, service-backed, and E2E test tiers."""

import time
from pathlib import Path
from typing import Dict, List, Optional

import jwt
from fastapi import FastAPI
from langgraph.checkpoint.memory import MemorySaver

from src.app.auth import Role, clear_auth_caches, reset_ownership_service
from src.app.core.config import Settings, get_settings
from src.app.main import create_app
from src.app.memory.service import MemoryService, get_memory_service, reset_memory_service
from src.app.memory.stores.chroma_memory_store import ChromaMemoryStore
from src.app.memory.working_memory import reset_checkpointer
from src.app.rag.chroma_store import ChromaVectorStore
from src.app.rag.embeddings import MockEmbeddingProvider
from src.app.rag.service import RAGService, get_rag_service, reset_rag_service
from src.app.services.mcp_service import reset_mcp_service

INTEGRATION_JWT_SECRET = "phase-g-integration-jwt-signing-secret-32chars!"
INTEGRATION_ISSUER = "https://idp.phase-g.example.com"
INTEGRATION_AUDIENCE = "multi-agent-platform-api"


def reset_all_platform_singletons() -> None:
    """Clear global caches and singleton instances between integration test runs."""
    clear_auth_caches()
    reset_ownership_service()
    reset_memory_service()
    reset_rag_service()
    reset_mcp_service()
    reset_checkpointer()


def mint_jwt_token(
    user_id: str,
    roles: List[str],
    tenant_id: str = "tenant-alpha",
    secret: str = INTEGRATION_JWT_SECRET,
    issuer: str = INTEGRATION_ISSUER,
    audience: str = INTEGRATION_AUDIENCE,
    expires_in_seconds: int = 3600,
) -> str:
    """Create a signed HS256 JWT token for authenticated API and E2E integration tests."""
    now = int(time.time())
    payload = {
        "sub": user_id,
        "roles": roles,
        "tenant_id": tenant_id,
        "iss": issuer,
        "aud": audience,
        "iat": now,
        "nbf": now - 5,
        "exp": now + expires_in_seconds,
    }
    return jwt.encode(payload, secret, algorithm="HS256")


def auth_headers(
    user_id: str,
    role: Role = Role.OPERATOR,
    tenant_id: str = "tenant-alpha",
) -> Dict[str, str]:
    """Build Authorization Bearer headers for a test user."""
    token = mint_jwt_token(user_id=user_id, roles=[role.value], tenant_id=tenant_id)
    return {"Authorization": f"Bearer {token}"}


def build_integration_settings(
    *,
    rag_dir: Optional[Path] = None,
    memory_dir: Optional[Path] = None,
    mcp_enabled: bool = False,
    mcp_allowed_tools: Optional[List[str]] = None,
    max_tool_calls_per_run: int = 10,
    tool_execution_timeout: float = 30.0,
    rag_max_file_size_bytes: int = 1_000_000,
) -> Settings:
    """Build deterministic integration Settings with strict JWT auth and real local stores."""
    return Settings(
        app_env="testing",
        log_level="INFO",
        checkpoint_backend="memory",
        llm_provider="mock",
        rag_enabled=True,
        rag_embedding_provider="mock",
        rag_persist_directory=str(rag_dir) if rag_dir else None,
        rag_max_file_size_bytes=rag_max_file_size_bytes,
        memory_enabled=True,
        memory_persist_directory=str(memory_dir) if memory_dir else None,
        memory_similarity_threshold=0.0,
        mcp_enabled=mcp_enabled,
        mcp_local_server_enabled=mcp_enabled,
        mcp_local_server_name="local",
        mcp_allowed_tools=mcp_allowed_tools or ["mcp.local.calculator", "mcp.local.text_stats"],
        telemetry_enabled=True,
        telemetry_exporter="memory",
        telemetry_record_payloads=False,
        max_tool_calls_per_run=max_tool_calls_per_run,
        tool_failure_disable_threshold=3,
        tool_execution_timeout=tool_execution_timeout,
        auth_mode="jwt",
        jwt_secret_key=INTEGRATION_JWT_SECRET,
        jwt_issuer=INTEGRATION_ISSUER,
        jwt_audience=INTEGRATION_AUDIENCE,
    )


def create_service_backed_app(
    tmp_path: Path,
    *,
    mcp_enabled: bool = True,
    max_tool_calls_per_run: int = 10,
    tool_execution_timeout: float = 30.0,
    rag_max_file_size_bytes: int = 1_000_000,
    embedding_dim: int = 16,
) -> tuple[FastAPI, Settings, RAGService, MemoryService, MemorySaver]:
    """Assemble a FastAPI app wired to real disk-persisted ChromaDB stores and optional MCP."""
    rag_dir = tmp_path / "chroma_rag"
    mem_dir = tmp_path / "chroma_memory"
    settings = build_integration_settings(
        rag_dir=rag_dir,
        memory_dir=mem_dir,
        mcp_enabled=mcp_enabled,
        max_tool_calls_per_run=max_tool_calls_per_run,
        tool_execution_timeout=tool_execution_timeout,
        rag_max_file_size_bytes=rag_max_file_size_bytes,
    )
    embedder = MockEmbeddingProvider(dimension=embedding_dim)
    rag_store = ChromaVectorStore(
        collection_name=f"phase_g_kb_{tmp_path.name}",
        persist_directory=str(rag_dir),
    )
    rag_service = RAGService(
        vector_store=rag_store,
        embedding_provider=embedder,
        settings=settings,
    )
    mem_store = ChromaMemoryStore(
        collection_name=f"phase_g_mem_{tmp_path.name}",
        persist_directory=str(mem_dir),
        embedding_provider=embedder,
    )
    mem_service = MemoryService(store=mem_store, settings=settings)
    checkpointer = MemorySaver()

    app = create_app()
    app.dependency_overrides[get_settings] = lambda: settings
    app.dependency_overrides[get_rag_service] = lambda: rag_service
    app.dependency_overrides[get_memory_service] = lambda: mem_service
    return app, settings, rag_service, mem_service, checkpointer
