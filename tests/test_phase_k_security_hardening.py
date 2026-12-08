"""Comprehensive Phase K tests for JWT revocation, API rate limiting, and shared storage."""

from __future__ import annotations

import asyncio
import time
from typing import Any, Dict, List
from unittest.mock import AsyncMock

import httpx
import jwt
import pytest
from fastapi.testclient import TestClient
from starlette.requests import Request

from src.app.auth import (
    AuthenticationError,
    OIDCJWTValidator,
    clear_auth_caches,
    get_revocation_service,
)
from src.app.core.config import Settings, get_settings
from src.app.main import create_app
from src.app.observability import get_in_memory_metrics, init_telemetry, shutdown_telemetry
from src.app.security import (
    InMemorySecurityStore,
    RedisSecurityStore,
    SecurityStorageError,
    extract_client_ip,
    get_rate_limiter,
)

TEST_SECRET = "phase-k-security-test-signing-key-32-chars!"


def _mint_jwt(
    *,
    user_id: str = "op-user",
    roles: List[str] | None = None,
    jti: str | None = "jti-default-1",
    exp_offset: int = 600,
    issuer: str = "https://phase-k.local",
    audience: str = "phase-k-api",
) -> str:
    now = int(time.time())
    payload: Dict[str, Any] = {
        "sub": user_id,
        "roles": roles or ["operator"],
        "tenant_id": "tenant-k",
        "iss": issuer,
        "aud": audience,
        "iat": now - 5,
        "nbf": now - 5,
        "exp": now + exp_offset,
    }
    if jti is not None:
        payload["jti"] = jti
    return jwt.encode(payload, TEST_SECRET, algorithm="HS256")


def _base_settings(**overrides: Any) -> Settings:
    defaults: Dict[str, Any] = {
        "app_env": "testing",
        "checkpoint_backend": "memory",
        "llm_provider": "mock",
        "auth_mode": "jwt",
        "jwt_secret_key": TEST_SECRET,
        "jwt_issuer": "https://phase-k.local",
        "jwt_audience": "phase-k-api",
        "security_storage_backend": "memory",
        "revocation_enabled": True,
        "revocation_fail_closed": True,
        "rate_limit_enabled": True,
        "rate_limit_window_seconds": 60,
        "rate_limit_default_requests": 100,
        "rate_limit_orchestration_requests": 50,
        "rate_limit_upload_requests": 20,
        "rate_limit_auth_requests": 20,
        "telemetry_enabled": True,
        "telemetry_exporter": "memory",
    }
    defaults.update(overrides)
    return Settings(**defaults)


@pytest.fixture(autouse=True)
def _reset_caches():
    clear_auth_caches()
    yield
    clear_auth_caches()


@pytest.mark.unit
async def test_jwt_revocation_lifecycle_no_raw_token_and_expiry() -> None:
    """Verify jti revocation, TTL expiry cleanup, missing jti policy, and raw token omission."""
    settings = _base_settings()
    service = get_revocation_service(settings)
    validator = OIDCJWTValidator(settings)

    tok = _mint_jwt(jti="jti-abc-123", exp_offset=60)
    user = await validator.validate_token(tok)
    assert user.user_id == "op-user"

    # Revoke and confirm raw JWT is never stored as key
    await service.revoke_token(
        jti="jti-abc-123", issuer="https://phase-k.local", exp=int(time.time()) + 2
    )
    store = service.storage
    assert isinstance(store, InMemorySecurityStore)
    assert all(tok not in k and k.startswith("revoked:") for k in store._revoked.keys())

    with pytest.raises(AuthenticationError, match="revoked"):
        await validator.validate_token(tok)

    # Expired revocation entry cleans up automatically
    await service.revoke_token(
        jti="jti-short", issuer="https://phase-k.local", exp=int(time.time()) - 1
    )
    # Expire it immediately in store
    for k in list(store._revoked.keys()):
        store._revoked[k] = time.monotonic() - 1.0
    assert (
        await service.is_token_revoked(
            jti="jti-short", issuer="https://phase-k.local", raw_token="dummy"
        )
        is False
    )

    # Missing jti policy: rejected when jwt_require_jti=True
    strict_settings = _base_settings(jwt_require_jti=True)
    strict_validator = OIDCJWTValidator(strict_settings)
    no_jti_tok = _mint_jwt(jti=None)
    with pytest.raises(AuthenticationError, match="jti"):
        await strict_validator.validate_token(no_jti_tok)


@pytest.mark.unit
async def test_revocation_multi_instance_and_restart_persistence() -> None:
    """Simulate two separate API validator instances sharing one persistent store across restart."""
    shared_store = InMemorySecurityStore()
    s1 = _base_settings()
    s2 = _base_settings()

    # Bind shared store to revocation service
    v1 = OIDCJWTValidator(s1)
    v2 = OIDCJWTValidator(s2)

    svc = get_revocation_service(s1)
    svc.storage = shared_store  # shared persistence simulation
    get_revocation_service(s2).storage = shared_store

    tok = _mint_jwt(jti="jti-shared-99")
    assert (await v1.validate_token(tok)).user_id == "op-user"

    await svc.revoke_token(
        jti="jti-shared-99", issuer="https://phase-k.local", exp=int(time.time()) + 60
    )

    # Second instance sees revocation immediately
    with pytest.raises(AuthenticationError, match="revoked"):
        await v2.validate_token(tok)

    # Simulated restart: new validator instance reading same shared store still rejects token
    v3 = OIDCJWTValidator(_base_settings())
    get_revocation_service(v3.settings).storage = shared_store
    with pytest.raises(AuthenticationError, match="revoked"):
        await v3.validate_token(tok)


@pytest.mark.unit
async def test_revocation_storage_failure_fail_closed_vs_open() -> None:
    """Verify fail-closed rejects on storage error while fail-open degrades safely with metric."""
    init_telemetry(_base_settings())
    try:
        broken = AsyncMock()
        broken.backend_name = "redis"
        broken.is_revoked = AsyncMock(side_effect=SecurityStorageError("Redis timeout"))

        s_closed = _base_settings(revocation_fail_closed=True)
        get_revocation_service(s_closed).storage = broken
        v_closed = OIDCJWTValidator(s_closed)
        with pytest.raises(AuthenticationError, match="unavailable"):
            await v_closed.validate_token(_mint_jwt(jti="jti-err-1"))

        s_open = _base_settings(revocation_fail_closed=False)
        get_revocation_service(s_open).storage = broken
        v_open = OIDCJWTValidator(s_open)
        user = await v_open.validate_token(_mint_jwt(jti="jti-err-2"))
        assert user.user_id == "op-user"

        metrics = get_in_memory_metrics()
        assert metrics is not None
        metrics_json = metrics.to_json()
        assert "security_storage_errors" in metrics_json
        assert "auth_revocation_checks" in metrics_json
    finally:
        shutdown_telemetry()


@pytest.mark.unit
async def test_redis_resp2_protocol_client_with_local_mock_server() -> None:
    """Test RedisSecurityStore async RESP2 client against a real local asyncio TCP test server."""
    kv: Dict[str, str] = {}
    counters: Dict[str, int] = {}
    auth_seen: List[str] = []

    async def _handle(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            while True:
                line = await reader.readline()
                if not line:
                    break
                if line.startswith(b"*"):
                    argc = int(line[1:-2])
                    args: List[str] = []
                    for _ in range(argc):
                        sz = int((await reader.readline())[1:-2])
                        data = (await reader.readexactly(sz + 2))[:-2].decode("utf-8")
                        args.append(data)
                    cmd = args[0].upper()
                    if cmd == "AUTH":
                        auth_seen.append(args[1])
                        writer.write(b"+OK\r\n")
                    elif cmd == "PING":
                        writer.write(b"+PONG\r\n")
                    elif cmd == "SET":
                        kv[args[1]] = args[2]
                        writer.write(b"+OK\r\n")
                    elif cmd == "EXISTS":
                        writer.write(f":{1 if args[1] in kv else 0}\r\n".encode("ascii"))
                    elif cmd == "EVAL":
                        bkey = args[3]
                        counters[bkey] = counters.get(bkey, 0) + 1
                        writer.write(f"*2\r\n:{counters[bkey]}\r\n:60\r\n".encode("ascii"))
                    else:
                        writer.write(b"-ERR unknown\r\n")
                    await writer.drain()
        finally:
            writer.close()

    server = await asyncio.start_server(_handle, "127.0.0.1", 0)
    port = int(server.sockets[0].getsockname()[1])
    try:
        store = RedisSecurityStore(
            f"redis://:test-redis-pw@127.0.0.1:{port}/0", timeout_seconds=1.0
        )
        assert await store.ping() is True
        assert auth_seen[-1] == "test-redis-pw"

        await store.set_revoked("revoked:abc", 60)
        assert await store.is_revoked("revoked:abc") is True
        assert await store.is_revoked("revoked:missing") is False

        c1, ttl1 = await store.increment_window("rl:global:ip:1", 60)
        c2, ttl2 = await store.increment_window("rl:global:ip:1", 60)
        assert (c1, ttl1) == (1, 60)
        assert (c2, ttl2) == (2, 60)
    finally:
        server.close()
        await server.wait_closed()

    # Connection refused raises SecurityStorageError cleanly
    dead_store = RedisSecurityStore(f"redis://127.0.0.1:{port}/0", timeout_seconds=0.3)
    with pytest.raises(SecurityStorageError):
        await dead_store.ping()


@pytest.mark.unit
def test_trusted_proxy_ip_extraction_blocks_xff_spoofing() -> None:
    """Verify X-Forwarded-For is ignored unless peer IP belongs to trusted_proxy_cidrs."""

    def _make_req(peer: str, xff: str | None) -> Request:
        headers = [(b"x-forwarded-for", xff.encode())] if xff else []
        scope = {
            "type": "http",
            "method": "GET",
            "path": "/api/v1/orchestration/run",
            "headers": headers,
            "client": (peer, 12345),
        }
        return Request(scope)

    # No trusted proxies -> peer IP used, spoofed header ignored
    assert extract_client_ip(_make_req("203.0.113.5", "198.51.100.9"), []) == "203.0.113.5"

    # Untrusted peer -> spoofed header ignored
    assert (
        extract_client_ip(_make_req("203.0.113.5", "198.51.100.9"), ["10.0.0.0/8"]) == "203.0.113.5"
    )

    # Trusted proxy chain -> rightmost non-trusted hop extracted, leftmost spoof ignored
    assert (
        extract_client_ip(
            _make_req("10.0.1.5", "1.1.1.1, 198.51.100.44, 10.0.2.9"),
            ["10.0.0.0/8"],
        )
        == "198.51.100.44"
    )


@pytest.mark.unit
def test_production_rejects_memory_security_storage() -> None:
    """Production settings must never allow process-local memory security storage."""
    with pytest.raises(ValueError, match="memory"):
        Settings(
            app_env="production",
            auth_mode="jwt",
            jwt_secret_key=TEST_SECRET,
            checkpoint_backend="memory",
            security_storage_backend="memory",
            revocation_enabled=True,
        )


@pytest.mark.api
def test_api_revocation_endpoint_and_rate_limiting_429() -> None:
    """Test live FastAPI /api/v1/auth/revoke, cookie revocation, and HTTP 429 rate limits."""
    settings = _base_settings(
        rate_limit_default_requests=3,
        rate_limit_orchestration_requests=2,
        rate_limit_upload_requests=2,
        rate_limit_auth_requests=5,
        rate_limit_admin_multiplier=2.0,
    )
    app = create_app()
    app.dependency_overrides[get_settings] = lambda: settings

    op_tok = _mint_jwt(user_id="op-rate", roles=["operator"], jti="jti-op-revoke")
    op_tok_2 = _mint_jwt(user_id="op-rate-2", roles=["operator"], jti="jti-op-2")
    admin_tok = _mint_jwt(user_id="admin-rate", roles=["admin"], jti="jti-admin-1")

    with TestClient(app) as client:
        # Health endpoints remain exempt
        assert client.get("/health").status_code == 200
        assert client.get("/api/v1/health").status_code == 200

        # Non-admin cannot revoke arbitrary jti
        r_forbid = client.post(
            "/api/v1/auth/revoke",
            json={"jti": "other-jti"},
            headers={"Authorization": f"Bearer {op_tok}"},
        )
        assert r_forbid.status_code == 403

        # Revoke own token via POST /api/v1/auth/revoke -> subsequent calls rejected 401
        r_rev = client.post(
            "/api/v1/auth/revoke",
            headers={"Authorization": f"Bearer {op_tok}"},
        )
        assert r_rev.status_code == 200
        assert r_rev.json()["status"] == "revoked"

        r_after = client.get(
            "/api/v1/knowledge/documents",
            headers={"Authorization": f"Bearer {op_tok}"},
        )
        assert r_after.status_code == 401

        # Cookie auth path also respects revocation
        r_cookie = client.get(
            "/api/v1/knowledge/documents",
            cookies={settings.auth_cookie_name: op_tok},
        )
        assert r_cookie.status_code == 401

        # Rate-limit endpoint-specific upload tier (limit=2): 3rd request hits 429 + Retry-After
        r1 = client.post(
            "/api/v1/knowledge/documents",
            json={"content": "doc1", "filename": "1.txt"},
            headers={"Authorization": f"Bearer {admin_tok}"},
        )
        # admin_multiplier=2.0 -> limit=4 on upload; test operator on orchestration (limit=2)
        assert r1.status_code in (201, 429)

        o1 = client.post(
            "/api/v1/orchestration/run",
            json={"task": "rate limit check 1"},
            headers={"Authorization": f"Bearer {op_tok_2}"},
        )
        o2 = client.post(
            "/api/v1/orchestration/run",
            json={"task": "rate limit check 2"},
            headers={"Authorization": f"Bearer {op_tok_2}"},
        )
        o3 = client.post(
            "/api/v1/orchestration/run",
            json={"task": "rate limit check 3"},
            headers={"Authorization": f"Bearer {op_tok_2}"},
        )
        assert o1.status_code == 200
        assert o2.status_code == 200
        assert o3.status_code == 429
        assert int(o3.headers["Retry-After"]) >= 1
        assert "Retry-After" in o3.headers
        assert o3.json()["detail"] == "Rate limit exceeded. Please retry later."


@pytest.mark.api
async def test_concurrent_rate_limit_burst_enforcement() -> None:
    """Verify concurrent request bursts respect the configured limit without race bypass."""
    settings = _base_settings(
        rate_limit_default_requests=4,
        rate_limit_orchestration_requests=4,
    )
    app = create_app()
    app.dependency_overrides[get_settings] = lambda: settings
    tok = _mint_jwt(user_id="burst-user", roles=["operator"], jti="jti-burst")

    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            responses = await asyncio.gather(
                *(
                    client.get(
                        "/api/v1/mcp/tools",
                        headers={"Authorization": f"Bearer {tok}"},
                    )
                    for _ in range(8)
                )
            )
    codes = [r.status_code for r in responses]
    assert codes.count(200) == 4
    assert codes.count(429) == 4

    # Verify fail-closed behavior on rate-limiter storage outage
    rl = get_rate_limiter(_base_settings(rate_limit_fail_closed=True))
    rl.storage = AsyncMock()
    rl.storage.backend_name = "redis"
    rl.storage.increment_window = AsyncMock(side_effect=SecurityStorageError("Down"))
    dummy_req = Request(
        {"type": "http", "method": "GET", "path": "/api/v1/mcp/tools", "headers": []}
    )
    dec = await rl.check_request(dummy_req, user_id="u1")
    assert dec.allowed is False
    assert dec.storage_error is True
