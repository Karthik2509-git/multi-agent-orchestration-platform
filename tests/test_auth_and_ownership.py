"""Comprehensive tests for authentication, RBAC authorization, and resource ownership."""

import time
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import jwt
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi import status
from fastapi.testclient import TestClient
from jwt.algorithms import RSAAlgorithm
from langgraph.checkpoint.memory import MemorySaver

from src.app.auth import (
    Permission,
    Role,
    clear_auth_caches,
    get_ownership_service,
    reset_ownership_service,
)
from src.app.core.config import Settings, get_settings
from src.app.llm.providers.mock import MockLLMProvider
from src.app.main import create_app
from src.app.mcp.adapters import MCPToolAdapter
from src.app.mcp.models import MCPToolDefinition
from src.app.memory.service import MemoryService, get_memory_service, reset_memory_service
from src.app.memory.stores.chroma_memory_store import ChromaMemoryStore
from src.app.models.schemas.llm import LLMResponse
from src.app.rag.chroma_store import ChromaVectorStore
from src.app.rag.embeddings import MockEmbeddingProvider
from src.app.rag.service import RAGService, get_rag_service, reset_rag_service
from src.app.tools.base import ToolResult
from src.app.tools.execution_context import ToolExecutionContext
from src.app.tools.http_tool import SafeHTTPGetTool
from src.app.tools.registry import ToolRegistry

TEST_HS256_SECRET = "test-jwt-signing-secret-with-at-least-32-chars!"
TEST_ISSUER = "https://auth.example.com"
TEST_AUDIENCE = "multi-agent-platform-api"


@pytest.fixture(autouse=True)
def _reset_auth_and_ownership():
    clear_auth_caches()
    reset_ownership_service()
    reset_memory_service()
    reset_rag_service()
    yield
    clear_auth_caches()
    reset_ownership_service()
    reset_memory_service()
    reset_rag_service()


def _make_hs256_token(
    sub: str,
    roles: list[str],
    tenant_id: str = "tenant-a",
    secret: str = TEST_HS256_SECRET,
    issuer: str = TEST_ISSUER,
    audience: str = TEST_AUDIENCE,
    exp_offset: int = 3600,
    nbf_offset: int = -10,
    algorithm: str = "HS256",
    extra_claims: dict | None = None,
) -> str:
    now = int(time.time())
    payload = {
        "sub": sub,
        "roles": roles,
        "tenant_id": tenant_id,
        "iss": issuer,
        "aud": audience,
        "iat": now,
        "nbf": now + nbf_offset,
        "exp": now + exp_offset,
    }
    if extra_claims:
        payload.update(extra_claims)
    return jwt.encode(payload, secret, algorithm=algorithm)


def _generate_rsa_keypair():
    private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    public_key = private_key.public_key()
    private_pem = private_key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    ).decode("utf-8")
    public_pem = public_key.public_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PublicFormat.SubjectPublicKeyInfo,
    ).decode("utf-8")
    jwk_dict = RSAAlgorithm.to_jwk(public_key, as_dict=True)
    jwk_dict["kid"] = "test-rsa-key-1"
    jwk_dict["use"] = "sig"
    jwk_dict["alg"] = "RS256"
    return private_key, private_pem, public_pem, jwk_dict


def _make_jwt_test_app(settings: Settings | None = None):
    cfg = settings or Settings(
        app_env="testing",
        checkpoint_backend="memory",
        memory_enabled=True,
        rag_enabled=True,
        rag_embedding_provider="mock",
        rag_persist_directory=None,
        memory_persist_directory=None,
        memory_similarity_threshold=0.0,
        auth_mode="jwt",
        jwt_secret_key=TEST_HS256_SECRET,
        jwt_issuer=TEST_ISSUER,
        jwt_audience=TEST_AUDIENCE,
    )
    app = create_app()
    app.dependency_overrides[get_settings] = lambda: cfg
    return app, cfg


def test_default_jwt_mode_rejects_unauthenticated_requests() -> None:
    """Protected routes fail closed with 401 while /health and /api/v1/health remain accessible."""
    app, _ = _make_jwt_test_app()
    with TestClient(app) as client:
        assert client.get("/health").status_code == status.HTTP_200_OK
        assert client.get("/api/v1/health").status_code == status.HTTP_200_OK

        for method, path, kwargs in [
            ("post", "/api/v1/agent/run", {"json": {"task": "hello"}}),
            ("post", "/api/v1/orchestration/run", {"json": {"task": "hello"}}),
            ("post", "/api/v1/orchestration/replay", {"json": {"source_thread_id": "t1"}}),
            ("get", "/api/v1/hitl/pending/t1", {}),
            ("post", "/api/v1/hitl/resume/t1", {"json": {"decision": "approve"}}),
            ("get", "/api/v1/knowledge/documents", {}),
            ("post", "/api/v1/knowledge/search", {"json": {"query": "test"}}),
            ("get", "/api/v1/memory", {}),
            ("post", "/api/v1/memory/consolidate", {}),
            ("get", "/api/v1/mcp/health", {}),
            ("get", "/api/v1/mcp/tools", {}),
            ("get", "/api/v1/llm/providers", {}),
        ]:
            resp = getattr(client, method)(path, **kwargs)
            assert resp.status_code == status.HTTP_401_UNAUTHORIZED, f"Expected 401 on {path}"


def test_jwt_validation_edge_cases_and_httponly_cookie() -> None:
    """Verify valid bearer/cookie tokens succeed and expired, forged, or malformed tokens fail."""
    app, cfg = _make_jwt_test_app()
    valid_token = _make_hs256_token("alice", ["operator"])
    expired_token = _make_hs256_token("alice", ["operator"], exp_offset=-60)
    wrong_sig_token = _make_hs256_token(
        "alice", ["operator"], secret="wrong-secret-key-not-valid-32-chars"
    )
    wrong_iss_token = _make_hs256_token("alice", ["operator"], issuer="https://evil.example.com")
    wrong_aud_token = _make_hs256_token("alice", ["operator"], audience="other-api")
    alg_none_token = jwt.encode(
        {
            "sub": "alice",
            "roles": ["admin"],
            "iss": TEST_ISSUER,
            "aud": TEST_AUDIENCE,
            "exp": int(time.time()) + 3600,
        },
        key=None,
        algorithm="none",
    )
    no_roles_token = _make_hs256_token("alice", [])

    with TestClient(app) as client:
        # Valid Bearer
        r_ok = client.get(
            "/api/v1/llm/providers",
            headers={"Authorization": f"Bearer {valid_token}"},
        )
        assert r_ok.status_code == status.HTTP_200_OK

        # Valid HTTPOnly BFF cookie
        client.cookies.set(cfg.auth_cookie_name, valid_token)
        r_cookie = client.get("/api/v1/llm/providers")
        assert r_cookie.status_code == status.HTTP_200_OK
        client.cookies.clear()

        # Invalid tokens rejected with 401
        for bad_token in [
            expired_token,
            wrong_sig_token,
            wrong_iss_token,
            wrong_aud_token,
            alg_none_token,
        ]:
            r_bad = client.get(
                "/api/v1/llm/providers",
                headers={"Authorization": f"Bearer {bad_token}"},
            )
            assert r_bad.status_code == status.HTTP_401_UNAUTHORIZED

        # Malformed header rejected
        r_malformed = client.get(
            "/api/v1/llm/providers",
            headers={"Authorization": "Basic dXNlcjpwYXNz"},
        )
        assert r_malformed.status_code == status.HTTP_401_UNAUTHORIZED

        # Deny-by-default when token has no roles/permissions
        r_forbidden = client.get(
            "/api/v1/llm/providers",
            headers={"Authorization": f"Bearer {no_roles_token}"},
        )
        assert r_forbidden.status_code == status.HTTP_403_FORBIDDEN


def test_oidc_discovery_and_jwks_rs256_validation() -> None:
    """Validate RS256 OIDC tokens using mocked OIDC discovery and JWKS endpoints."""
    private_key, _, _, jwk_dict = _generate_rsa_keypair()

    oidc_settings = Settings(
        app_env="testing",
        checkpoint_backend="memory",
        auth_mode="oidc",
        oidc_issuer=TEST_ISSUER,
        oidc_audience=TEST_AUDIENCE,
    )
    app, _ = _make_jwt_test_app(oidc_settings)

    now = int(time.time())
    rs256_token = jwt.encode(
        {
            "sub": "oidc-admin-1",
            "roles": ["admin"],
            "tenant_id": "org-1",
            "iss": TEST_ISSUER,
            "aud": TEST_AUDIENCE,
            "iat": now,
            "exp": now + 3600,
        },
        private_key,
        algorithm="RS256",
        headers={"kid": "test-rsa-key-1"},
    )

    discovery_doc = {"jwks_uri": f"{TEST_ISSUER}/protocol/openid-connect/certs"}
    jwks_doc = {"keys": [jwk_dict]}

    async def mock_get(url: str, *args, **kwargs):
        if url.endswith("/.well-known/openid-configuration"):
            return SimpleNamespace(json=lambda: discovery_doc, raise_for_status=lambda: None)
        if url == discovery_doc["jwks_uri"]:
            return SimpleNamespace(json=lambda: jwks_doc, raise_for_status=lambda: None)
        raise AssertionError(f"Unexpected URL requested: {url}")

    with patch("src.app.auth.providers.httpx.AsyncClient.get", side_effect=mock_get):
        with TestClient(app) as client:
            resp = client.get(
                "/api/v1/mcp/health",
                headers={"Authorization": f"Bearer {rs256_token}"},
            )
            assert resp.status_code == status.HTTP_200_OK

            # Tampered token with wrong kid / signature rejected
            other_priv, _, _, _ = _generate_rsa_keypair()
            forged = jwt.encode(
                {
                    "sub": "oidc-admin-1",
                    "roles": ["admin"],
                    "iss": TEST_ISSUER,
                    "aud": TEST_AUDIENCE,
                    "exp": now + 3600,
                },
                other_priv,
                algorithm="RS256",
                headers={"kid": "test-rsa-key-1"},
            )
            bad_resp = client.get(
                "/api/v1/mcp/health",
                headers={"Authorization": f"Bearer {forged}"},
            )
            assert bad_resp.status_code == status.HTTP_401_UNAUTHORIZED


def test_rbac_admin_vs_operator_permissions() -> None:
    """Operators cannot perform admin mutations (knowledge write/delete, replay, consolidate)."""
    app, settings = _make_jwt_test_app()
    store = ChromaVectorStore(collection_name="auth_rbac_kb", ephemeral=True)
    embedder = MockEmbeddingProvider(dimension=16)
    rag_svc = RAGService(vector_store=store, embedding_provider=embedder, settings=settings)
    mem_store = ChromaMemoryStore(
        collection_name="auth_rbac_mem",
        embedding_provider=embedder,
        ephemeral=True,
    )
    mem_svc = MemoryService(store=mem_store, settings=settings)
    app.dependency_overrides[get_rag_service] = lambda: rag_svc
    app.dependency_overrides[get_memory_service] = lambda: mem_svc

    operator_token = _make_hs256_token("op-1", [Role.OPERATOR.value])
    admin_token = _make_hs256_token("admin-1", [Role.ADMIN.value])

    with TestClient(app) as client:
        # Operator denied knowledge write
        op_write = client.post(
            "/api/v1/knowledge/documents",
            json={"content": "Secret doc", "filename": "secret.txt"},
            headers={"Authorization": f"Bearer {operator_token}"},
        )
        assert op_write.status_code == status.HTTP_403_FORBIDDEN

        # Admin allowed knowledge write
        adm_write = client.post(
            "/api/v1/knowledge/documents",
            json={"content": "Public corporate policy", "filename": "policy.txt"},
            headers={"Authorization": f"Bearer {admin_token}"},
        )
        assert adm_write.status_code == status.HTTP_201_CREATED
        doc_id = adm_write.json()["document_id"]

        # Operator denied knowledge delete
        op_del = client.delete(
            f"/api/v1/knowledge/documents/{doc_id}",
            headers={"Authorization": f"Bearer {operator_token}"},
        )
        assert op_del.status_code == status.HTTP_403_FORBIDDEN

        # Operator denied memory consolidate & orchestration replay
        op_consol = client.post(
            "/api/v1/memory/consolidate",
            headers={"Authorization": f"Bearer {operator_token}"},
        )
        assert op_consol.status_code == status.HTTP_403_FORBIDDEN

        op_replay = client.post(
            "/api/v1/orchestration/replay",
            json={"source_thread_id": "t1"},
            headers={"Authorization": f"Bearer {operator_token}"},
        )
        assert op_replay.status_code == status.HTTP_403_FORBIDDEN

        # Admin allowed consolidate and delete
        adm_consol = client.post(
            "/api/v1/memory/consolidate",
            headers={"Authorization": f"Bearer {admin_token}"},
        )
        assert adm_consol.status_code == status.HTTP_200_OK

        adm_del = client.delete(
            f"/api/v1/knowledge/documents/{doc_id}",
            headers={"Authorization": f"Bearer {admin_token}"},
        )
        assert adm_del.status_code == status.HTTP_200_OK


@pytest.mark.asyncio
async def test_tool_registry_enforces_mcp_and_sensitive_tool_permissions() -> None:
    """Operators without mcp:execute or tool:sensitive cannot bypass RBAC inside ToolRegistry."""
    registry = ToolRegistry()
    registry.register(SafeHTTPGetTool(allowed_domains=["example.com"]))

    mock_mcp_client = AsyncMock()
    mock_mcp_client.call_tool = AsyncMock(
        return_value=ToolResult(success=True, data={"echo": "hello"})
    )
    mcp_def = MCPToolDefinition(
        name="mcp.local.echo",
        original_name="echo",
        server_name="local",
        description="Echo MCP tool",
        input_schema={"type": "object", "properties": {"msg": {"type": "string"}}},
    )
    mcp_tool = MCPToolAdapter(definition=mcp_def, client=mock_mcp_client)
    registry.register(mcp_tool)

    operator_ctx = ToolExecutionContext(
        enforce_permissions=True,
        user_permissions=[Permission.AGENT_RUN.value],
    )
    http_res = await registry.execute(
        "http_get",
        {"url": "https://example.com"},
        context=operator_ctx,
    )
    assert http_res.success is False
    assert http_res.error_category == "authorization_error"

    mcp_res = await registry.execute(
        "mcp.local.echo",
        {"msg": "hello"},
        context=operator_ctx,
    )
    assert mcp_res.success is False
    assert mcp_res.error_category == "authorization_error"
    mock_mcp_client.call_tool.assert_not_awaited()

    admin_ctx = ToolExecutionContext(
        enforce_permissions=True,
        user_permissions=[p.value for p in Permission],
    )
    mcp_ok = await registry.execute(
        "mcp.local.echo",
        {"msg": "hello"},
        context=admin_ctx,
    )
    assert isinstance(mcp_ok, ToolResult)
    assert mcp_ok.success is True
    mock_mcp_client.call_tool.assert_awaited_once()


def test_cross_user_thread_hitl_and_takeover_ownership_isolation() -> None:
    """User B cannot inspect or resume User A's HITL thread; Operator cannot use take_over."""
    app, _ = _make_jwt_test_app()
    checkpointer = MemorySaver()
    mock_llm = MockLLMProvider(
        responses=[
            LLMResponse(content='{"next_agent": "final"}', model="mock-llm"),
            LLMResponse(content="Approved output.", model="mock-llm"),
        ]
    )

    alice_token = _make_hs256_token("alice", [Role.OPERATOR.value], tenant_id="tenant-1")
    bob_token = _make_hs256_token("bob", [Role.OPERATOR.value], tenant_id="tenant-1")
    other_tenant_admin = _make_hs256_token("eve-admin", [Role.ADMIN.value], tenant_id="tenant-2")
    same_tenant_admin = _make_hs256_token("alice-admin", [Role.ADMIN.value], tenant_id="tenant-1")

    thread_id = "owned-hitl-thread-1"

    with (
        patch("src.app.services.orchestration_service.get_llm_provider", return_value=mock_llm),
        patch("src.app.services.orchestration_service.get_checkpointer", return_value=checkpointer),
        patch("src.app.api.v1.endpoints.hitl.get_llm_provider", return_value=mock_llm),
        patch("src.app.api.v1.endpoints.hitl.get_checkpointer", return_value=checkpointer),
    ):
        with TestClient(app) as client:
            run_resp = client.post(
                "/api/v1/orchestration/run",
                json={
                    "task": "Need human signoff",
                    "thread_id": thread_id,
                    "require_human_review": True,
                },
                headers={"Authorization": f"Bearer {alice_token}"},
            )
            assert run_resp.status_code == status.HTTP_200_OK
            assert run_resp.json()["status"] == "interrupted"

            # Bob (same tenant, different user) blocked on pending & resume
            bob_pending = client.get(
                f"/api/v1/hitl/pending/{thread_id}",
                headers={"Authorization": f"Bearer {bob_token}"},
            )
            assert bob_pending.status_code == status.HTTP_403_FORBIDDEN

            bob_resume = client.post(
                f"/api/v1/hitl/resume/{thread_id}",
                json={"decision": "approve"},
                headers={"Authorization": f"Bearer {bob_token}"},
            )
            assert bob_resume.status_code == status.HTTP_403_FORBIDDEN

            # Cross-tenant Admin also blocked
            cross_tenant = client.get(
                f"/api/v1/hitl/pending/{thread_id}",
                headers={"Authorization": f"Bearer {other_tenant_admin}"},
            )
            assert cross_tenant.status_code == status.HTTP_403_FORBIDDEN

            # Operator cannot perform take_over even on own thread
            alice_takeover = client.post(
                f"/api/v1/hitl/resume/{thread_id}",
                json={"decision": "take_over", "override_output": "manual"},
                headers={"Authorization": f"Bearer {alice_token}"},
            )
            assert alice_takeover.status_code == status.HTTP_403_FORBIDDEN

            # Same-tenant Admin can inspect pending approval
            adm_pending = client.get(
                f"/api/v1/hitl/pending/{thread_id}",
                headers={"Authorization": f"Bearer {same_tenant_admin}"},
            )
            assert adm_pending.status_code == status.HTTP_200_OK
            assert adm_pending.json()["has_pending_approval"] is True

            # Owner Alice can approve and resume her own thread
            alice_resume = client.post(
                f"/api/v1/hitl/resume/{thread_id}",
                json={"decision": "approve"},
                headers={"Authorization": f"Bearer {alice_token}"},
            )
            assert alice_resume.status_code == status.HTTP_200_OK
            assert alice_resume.json()["status"] == "completed"


def test_cross_user_memory_and_knowledge_isolation() -> None:
    """Memory records and knowledge documents are isolated across owners and tenants."""
    app, settings = _make_jwt_test_app()
    embedder = MockEmbeddingProvider(dimension=16)
    rag_store = ChromaVectorStore(collection_name="auth_iso_kb", ephemeral=True)
    rag_svc = RAGService(vector_store=rag_store, embedding_provider=embedder, settings=settings)
    mem_store = ChromaMemoryStore(
        collection_name="auth_iso_mem",
        embedding_provider=embedder,
        ephemeral=True,
    )
    mem_svc = MemoryService(store=mem_store, settings=settings)
    app.dependency_overrides[get_rag_service] = lambda: rag_svc
    app.dependency_overrides[get_memory_service] = lambda: mem_svc

    alice_op = _make_hs256_token("alice", [Role.OPERATOR.value], tenant_id="tenant-1")
    bob_op = _make_hs256_token("bob", [Role.OPERATOR.value], tenant_id="tenant-1")
    admin_t1 = _make_hs256_token("admin-t1", [Role.ADMIN.value], tenant_id="tenant-1")
    admin_t2 = _make_hs256_token("admin-t2", [Role.ADMIN.value], tenant_id="tenant-2")

    with TestClient(app) as client:
        # Alice creates a memory
        m_resp = client.post(
            "/api/v1/memory",
            json={"content": "Alice private preference: dark theme.", "scope_id": "shared_scope"},
            headers={"Authorization": f"Bearer {alice_op}"},
        )
        assert m_resp.status_code == status.HTTP_201_CREATED
        alice_mem_id = m_resp.json()["memory"]["id"]

        # Bob cannot read, delete, list, or search Alice's memory even in same scope
        assert (
            client.get(
                f"/api/v1/memory/{alice_mem_id}",
                headers={"Authorization": f"Bearer {bob_op}"},
            ).status_code
            == status.HTTP_403_FORBIDDEN
        )
        assert (
            client.delete(
                f"/api/v1/memory/{alice_mem_id}",
                headers={"Authorization": f"Bearer {bob_op}"},
            ).status_code
            == status.HTTP_403_FORBIDDEN
        )
        bob_list = client.get(
            "/api/v1/memory",
            params={"scope_id": "shared_scope"},
            headers={"Authorization": f"Bearer {bob_op}"},
        )
        assert bob_list.status_code == status.HTTP_200_OK
        assert bob_list.json()["count"] == 0

        bob_search = client.post(
            "/api/v1/memory/search",
            json={"query": "dark theme", "scope_id": "shared_scope"},
            headers={"Authorization": f"Bearer {bob_op}"},
        )
        assert bob_search.status_code == status.HTTP_200_OK
        assert bob_search.json()["count"] == 0

        # Cross-tenant Admin also denied on Alice's memory
        assert (
            client.get(
                f"/api/v1/memory/{alice_mem_id}",
                headers={"Authorization": f"Bearer {admin_t2}"},
            ).status_code
            == status.HTTP_403_FORBIDDEN
        )

        # Tenant-1 Admin ingests a doc; Tenant-2 Admin cannot list, search, or delete it
        doc_resp = client.post(
            "/api/v1/knowledge/documents",
            json={"content": "Tenant 1 confidential roadmap item Alpha.", "filename": "t1.txt"},
            headers={"Authorization": f"Bearer {admin_t1}"},
        )
        assert doc_resp.status_code == status.HTTP_201_CREATED
        doc_id = doc_resp.json()["document_id"]

        t2_docs = client.get(
            "/api/v1/knowledge/documents",
            headers={"Authorization": f"Bearer {admin_t2}"},
        )
        assert t2_docs.status_code == status.HTTP_200_OK
        assert t2_docs.json()["total"] == 0

        t2_search = client.post(
            "/api/v1/knowledge/search",
            json={"query": "confidential roadmap"},
            headers={"Authorization": f"Bearer {admin_t2}"},
        )
        assert t2_search.status_code == status.HTTP_200_OK
        assert t2_search.json()["count"] == 0

        t2_delete = client.delete(
            f"/api/v1/knowledge/documents/{doc_id}",
            headers={"Authorization": f"Bearer {admin_t2}"},
        )
        assert t2_delete.status_code == status.HTTP_403_FORBIDDEN


def test_cross_tenant_replay_blocked_and_dev_mode_guards() -> None:
    """Verify tenant isolation on /replay, dev bypass opt-in gate, and production startup guards."""
    app, _ = _make_jwt_test_app()
    checkpointer = MemorySaver()
    mock_llm = MockLLMProvider(
        responses=[
            LLMResponse(content='{"next_agent": "final"}', model="mock-llm"),
            LLMResponse(content="Done.", model="mock-llm"),
        ]
    )
    t1_admin = _make_hs256_token("admin-1", [Role.ADMIN.value], tenant_id="tenant-1")
    t2_admin = _make_hs256_token("admin-2", [Role.ADMIN.value], tenant_id="tenant-2")

    with (
        patch("src.app.services.orchestration_service.get_llm_provider", return_value=mock_llm),
        patch("src.app.services.orchestration_service.get_checkpointer", return_value=checkpointer),
        patch("src.app.memory.working_memory.get_checkpointer", return_value=checkpointer),
    ):
        with TestClient(app) as client:
            r = client.post(
                "/api/v1/orchestration/run",
                json={"task": "Baseline task", "thread_id": "replay-src-1"},
                headers={"Authorization": f"Bearer {t1_admin}"},
            )
            assert r.status_code == status.HTTP_200_OK

            replay_forbidden = client.post(
                "/api/v1/orchestration/replay",
                json={"source_thread_id": "replay-src-1"},
                headers={"Authorization": f"Bearer {t2_admin}"},
            )
            assert replay_forbidden.status_code == status.HTTP_403_FORBIDDEN

    # Ownership records preserved via OwnershipService
    assert get_ownership_service() is not None

    # auth_mode="dev" without auth_dev_bypass_enabled=True MUST fail closed (401)
    dev_closed_settings = Settings(
        app_env="testing", auth_mode="dev", auth_dev_bypass_enabled=False
    )
    closed_app, _ = _make_jwt_test_app(dev_closed_settings)
    with TestClient(closed_app) as client:
        assert client.get("/api/v1/llm/providers").status_code == status.HTTP_401_UNAUTHORIZED

    # Production config rejects dev auth, weak JWT secrets, and missing startup auth keys
    with pytest.raises(ValueError, match="Development authentication bypass"):
        Settings(
            _env_file=None,
            app_env="production",
            auth_mode="dev",
            postgres_password="VeryStrongProductionPassword!99",
        )

    with pytest.raises(ValueError, match="Development authentication bypass"):
        Settings(
            _env_file=None,
            app_env="production",
            auth_mode="jwt",
            auth_dev_bypass_enabled=True,
            postgres_password="VeryStrongProductionPassword!99",
        )

    with pytest.raises(ValueError, match="at least 32 characters"):
        Settings(
            _env_file=None,
            app_env="production",
            auth_mode="jwt",
            jwt_secret_key="too-short",
            postgres_password="VeryStrongProductionPassword!99",
        )

    missing_keys_prod = Settings(
        _env_file=None,
        app_env="production",
        checkpoint_backend="postgres",
        postgres_password="VeryStrongProductionPassword!99",
        auth_mode="jwt",
        jwt_secret_key="",
        jwt_public_key="",
    )
    with pytest.raises(RuntimeError, match="JWT_SECRET_KEY or JWT_PUBLIC_KEY"):
        missing_keys_prod.validate_production_startup()
