"""Phase D regression tests for persistence, DSN encoding, concurrency, and readiness."""

import asyncio
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import status
from fastapi.testclient import TestClient
from pydantic import ValidationError

from src.app.core.config import Settings, get_settings
from src.app.main import app
from src.app.memory.models import MemoryRecord, MemoryType
from src.app.memory.stores.chroma_memory_store import ChromaMemoryStore
from src.app.memory.working_memory import (
    check_postgres_readiness,
    get_checkpointer,
    normalize_postgres_dsn,
    reset_checkpointer,
    set_connection_pool,
)
from src.app.rag.chroma_store import ChromaVectorStore
from src.app.rag.embeddings import MockEmbeddingProvider
from src.app.rag.service import RAGService


def test_postgres_dsn_url_encodes_special_password_characters() -> None:
    """Passwords with reserved URI characters must be safely percent-encoded."""
    settings = Settings(
        _env_file=None,
        app_env="production",
        checkpoint_backend="postgres",
        postgres_server="db.internal",
        postgres_port=5432,
        postgres_db="orch/db",
        postgres_user="app@user",
        postgres_password="p@ss:word/with?special#chars%",
    )
    expected_dsn = (
        "postgresql://app%40user:p%40ss%3Aword%2Fwith%3Fspecial%23chars%25"
        "@db.internal:5432/orch%2Fdb"
    )
    assert settings.database_url == expected_dsn


def test_production_validator_rejects_weak_password_in_explicit_database_url() -> None:
    """Production mode must reject insecure default passwords inside explicit DATABASE_URL."""
    with pytest.raises(ValidationError) as exc_info:
        Settings(
            _env_file=None,
            app_env="production",
            checkpoint_backend="postgres",
            postgres_password="V3ry$tr0ngPassword!",
            database_url="postgresql+asyncpg://postgres:changeme_in_production@rds:5432/app",
        )
    assert "Insecure default POSTGRES_PASSWORD" in str(exc_info.value)


def test_normalize_postgres_dsn_handles_asyncpg_and_postgres_schemes() -> None:
    """DSN normalizer converts SQLAlchemy/legacy schemes to psycopg-compatible URIs."""
    assert (
        normalize_postgres_dsn("postgresql+asyncpg://u:p@host:5432/db")
        == "postgresql://u:p@host:5432/db"
    )
    assert normalize_postgres_dsn("postgres://u:p@host:5432/db") == "postgresql://u:p@host:5432/db"
    with pytest.raises(ValueError):
        normalize_postgres_dsn("")


@pytest.mark.asyncio
async def test_concurrent_get_checkpointer_initializes_once() -> None:
    """Concurrent get_checkpointer() calls serialize via lock to prevent connection pool leaks."""
    reset_checkpointer()
    settings = Settings(checkpoint_backend="postgres", postgres_password="test_password")
    init_calls = 0

    async def fake_init(cfg=None):
        nonlocal init_calls
        init_calls += 1
        await asyncio.sleep(0.02)
        cp = MagicMock()
        set_connection_pool(MagicMock(), cp)
        return cp

    try:
        with patch("src.app.memory.working_memory.init_checkpointer", side_effect=fake_init):
            results = await asyncio.gather(*(get_checkpointer(settings) for _ in range(6)))
            assert init_calls == 1
            assert all(r is results[0] for r in results)
    finally:
        reset_checkpointer()


@pytest.mark.asyncio
async def test_postgres_readiness_recovers_after_transient_outage() -> None:
    """Readiness reports False during outage and recovers to True once SELECT 1 succeeds."""
    reset_checkpointer()
    settings = Settings(checkpoint_backend="postgres", postgres_password="test_password")
    should_fail = True

    mock_conn = AsyncMock()

    async def fake_execute(query: str):
        if should_fail:
            raise ConnectionError("PostgreSQL temporarily unavailable")
        return None

    mock_conn.execute.side_effect = fake_execute

    class MockCtx:
        async def __aenter__(self):
            return mock_conn

        async def __aexit__(self, exc_type, exc_val, exc_tb):
            return None

    mock_pool = MagicMock()
    mock_pool.closed = False
    mock_pool.connection.return_value = MockCtx()
    set_connection_pool(mock_pool, MagicMock())

    try:
        assert await check_postgres_readiness(settings=settings) is False
        should_fail = False
        assert await check_postgres_readiness(settings=settings) is True
    finally:
        reset_checkpointer()


@pytest.mark.asyncio
async def test_chromadb_rag_and_memory_persist_across_restarts(tmp_path: Path) -> None:
    """Verify ChromaDB RAG documents and scoped memories survive store reconstruction."""
    rag_dir = str(tmp_path / "rag_chroma")
    mem_dir = str(tmp_path / "mem_chroma")
    embedder = MockEmbeddingProvider(dimension=16)

    # 1. Populate RAG & Memory stores, then drop instances (simulating restart)
    rag_store_1 = ChromaVectorStore(collection_name="persist_kb", persist_directory=rag_dir)
    rag_svc_1 = RAGService(vector_store=rag_store_1, embedding_provider=embedder)
    doc = await rag_svc_1.ingest_text(
        content="Persistent vector storage survives process restarts cleanly.",
        filename="persistence_spec.md",
    )

    mem_store_1 = ChromaMemoryStore(
        collection_name="persist_mem",
        persist_directory=mem_dir,
        embedding_provider=embedder,
    )
    saved_mem = await mem_store_1.add_memory(
        MemoryRecord(
            scope_id="tenant_persist",
            content="Remember persistent storage requirement across restarts.",
            memory_type=MemoryType.DOMAIN_FACT,
            importance=0.9,
        )
    )
    del rag_svc_1, rag_store_1, mem_store_1

    # 2. Re-open stores from the same disk paths and verify data remains intact
    rag_store_2 = ChromaVectorStore(collection_name="persist_kb", persist_directory=rag_dir)
    rag_svc_2 = RAGService(vector_store=rag_store_2, embedding_provider=embedder)
    docs = await rag_svc_2.list_documents()
    assert any(d["document_id"] == doc.id for d in docs)
    rag_hits = await rag_svc_2.retrieve(query="process restarts", top_k=3)
    assert len(rag_hits) >= 1
    assert any("Persistent vector storage" in h.content for h in rag_hits)

    mem_store_2 = ChromaMemoryStore(
        collection_name="persist_mem",
        persist_directory=mem_dir,
        embedding_provider=embedder,
    )
    reloaded = await mem_store_2.get_memory(saved_mem.id, scope_id="tenant_persist")
    assert reloaded is not None
    assert reloaded.content == saved_mem.content
    assert await mem_store_2.get_memory(saved_mem.id, scope_id="other_tenant") is None


def test_readiness_returns_503_when_chroma_path_unwritable(tmp_path: Path) -> None:
    """Readiness returns 503 if configured Chroma persistence directory is not writable."""
    blocking_file = tmp_path / "not_a_directory"
    blocking_file.write_text("file blocking mkdir", encoding="utf-8")

    bad_settings = Settings(
        app_env="testing",
        checkpoint_backend="memory",
        rag_enabled=True,
        rag_persist_directory=str(blocking_file / "chroma"),
        memory_enabled=False,
    )

    app.dependency_overrides[get_settings] = lambda: bad_settings
    try:
        with TestClient(app) as client:
            resp = client.get("/api/v1/health")
            assert resp.status_code == status.HTTP_503_SERVICE_UNAVAILABLE
            body = resp.json()
            assert body["status"] == "unhealthy"
            assert body["dependencies"]["vector_store"] == "unhealthy"
            assert body["dependencies"]["redis"] == "non_critical"
    finally:
        app.dependency_overrides.clear()
