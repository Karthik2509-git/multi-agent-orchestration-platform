"""Phase K.1 adversarial security verification and failure-injection test suite.

Test categories are explicitly marked and scoped:
- Unit tests: validation, cache-key isolation, RESP/SQL error normalization, IP extraction.
- Concurrency & multi-instance simulation tests: two validator/limiter instances over shared
  local asyncio RESP2 TCP or strict SQL pool test doubles.
- API & failure-injection tests: live FastAPI ASGI paths under injected outages/malformed replies.

NOTE: None of the Redis or PostgreSQL tests below execute against a live external Redis 7
or PostgreSQL 16 server; those require live container services (`OVR-01`, `OVR-02`, `OVR-08`).
"""

from __future__ import annotations

import asyncio
import base64
import time
from typing import Any, Dict, List, Optional, Tuple
from unittest.mock import AsyncMock

import httpx
import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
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
from src.app.memory.working_memory import set_connection_pool
from src.app.observability import get_in_memory_metrics, init_telemetry, shutdown_telemetry
from src.app.security import (
    PostgresSecurityStore,
    RedisSecurityStore,
    SecurityStorageError,
    extract_client_ip,
    get_rate_limiter,
)

TEST_SECRET = "phase-k1-adversarial-test-secret-key-32c!"


def _mint_hs256(
    *,
    user_id: str = "op-k1",
    roles: List[str] | None = None,
    jti: str | None = "jti-k1-1",
    exp_offset: int = 600,
    issuer: str = "https://phase-k1.local",
    audience: str = "phase-k1-api",
) -> str:
    now = int(time.time())
    payload: Dict[str, Any] = {
        "sub": user_id,
        "roles": roles or ["operator"],
        "tenant_id": "tenant-k1",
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
        "jwt_issuer": "https://phase-k1.local",
        "jwt_audience": "phase-k1-api",
        "security_storage_backend": "memory",
        "revocation_enabled": True,
        "revocation_fail_closed": True,
        "rate_limit_enabled": True,
        "rate_limit_window_seconds": 60,
        "rate_limit_default_requests": 100,
        "rate_limit_orchestration_requests": 50,
        "rate_limit_upload_requests": 20,
        "rate_limit_auth_requests": 20,
        "rate_limit_admin_multiplier": 2.0,
        "rate_limit_fail_closed": False,
        "telemetry_enabled": True,
        "telemetry_exporter": "memory",
    }
    defaults.update(overrides)
    return Settings(**defaults)


@pytest.fixture(autouse=True)
def _reset_state():
    clear_auth_caches()
    set_connection_pool(None)
    yield
    clear_auth_caches()
    set_connection_pool(None)


def _rsa_jwk_pair(kid: str = "k1-kid-1") -> Tuple[Any, Dict[str, Any]]:
    private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    pub_numbers = private_key.public_key().public_numbers()

    def _b64uint(val: int) -> str:
        raw = val.to_bytes((val.bit_length() + 7) // 8, "big")
        return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")

    jwk = {
        "kty": "RSA",
        "use": "sig",
        "alg": "RS256",
        "kid": kid,
        "n": _b64uint(pub_numbers.n),
        "e": _b64uint(pub_numbers.e),
    }
    return private_key, jwk


# ---------------------------------------------------------------------------
# 1. Adversarial JWT Revocation, Policy Cache, OIDC & Replay Tests
# ---------------------------------------------------------------------------


@pytest.mark.api
def test_revocation_edge_cases_whitespace_issuer_default_and_replay() -> None:
    """Verify whitespace jti rejection, admin issuer default, and revoked-token replay block."""
    settings = _base_settings(rate_limit_auth_requests=20)
    app = create_app()
    app.dependency_overrides[get_settings] = lambda: settings

    admin_tok = _mint_hs256(user_id="admin-1", roles=["admin"], jti="jti-admin-main")
    victim_tok = _mint_hs256(user_id="op-victim", roles=["operator"], jti="jti-victim-target")
    self_rev_tok = _mint_hs256(user_id="op-self", roles=["operator"], jti="jti-self-1")

    with TestClient(app) as client:
        # 1) Whitespace-only jti must fail validation (422), never crash with 500
        r_blank = client.post(
            "/api/v1/auth/revoke",
            json={"jti": "   "},
            headers={"Authorization": f"Bearer {admin_tok}"},
        )
        assert r_blank.status_code == 422

        # 2) Admin explicit revocation omitting issuer uses configured jwt_issuer -> rejects victim
        r_admin_rev = client.post(
            "/api/v1/auth/revoke",
            json={"jti": "jti-victim-target"},
            headers={"Authorization": f"Bearer {admin_tok}"},
        )
        assert r_admin_rev.status_code == 200
        assert (
            client.get(
                "/api/v1/knowledge/documents",
                headers={"Authorization": f"Bearer {victim_tok}"},
            ).status_code
            == 401
        )
        # Admin's own token stays valid
        assert (
            client.get(
                "/api/v1/knowledge/documents",
                headers={"Authorization": f"Bearer {admin_tok}"},
            ).status_code
            == 200
        )

        # 3) Concurrent / duplicate self-revocation + replay against /revoke returns 401
        assert (
            client.post(
                "/api/v1/auth/revoke",
                headers={"Authorization": f"Bearer {self_rev_tok}"},
            ).status_code
            == 200
        )
        assert (
            client.post(
                "/api/v1/auth/revoke",
                headers={"Authorization": f"Bearer {self_rev_tok}"},
            ).status_code
            == 401
        )


@pytest.mark.api
def test_validator_cache_does_not_leak_stale_jti_or_fail_closed_policy() -> None:
    """Changing jwt_require_jti on identical key/issuer must not reuse stale validator policy."""
    app = create_app()
    no_jti_tok = _mint_hs256(user_id="op-nojti", roles=["operator"], jti=None)

    loose_settings = _base_settings(jwt_require_jti=False)
    app.dependency_overrides[get_settings] = lambda: loose_settings
    with TestClient(app) as client:
        assert (
            client.get(
                "/api/v1/mcp/tools", headers={"Authorization": f"Bearer {no_jti_tok}"}
            ).status_code
            == 200
        )

    # Tighten policy WITHOUT calling clear_auth_caches() explicitly
    strict_settings = _base_settings(jwt_require_jti=True)
    app.dependency_overrides[get_settings] = lambda: strict_settings
    with TestClient(app) as client:
        res = client.get("/api/v1/mcp/tools", headers={"Authorization": f"Bearer {no_jti_tok}"})
        assert res.status_code == 401
        assert "jti" in res.json()["detail"].lower()


@pytest.mark.api
def test_oidc_mode_rs256_revocation_across_bearer_and_cookie(monkeypatch) -> None:
    """Verify revocation works under AUTH_MODE=oidc (RS256 JWKS) via Bearer and Cookie."""
    priv_key, jwk = _rsa_jwk_pair("oidc-k1-kid")
    jwks_payload = {"keys": [jwk]}

    class _MockResponse:
        def __init__(self, data: Dict[str, Any]) -> None:
            self._data = data

        def raise_for_status(self) -> None:
            return None

        def json(self) -> Dict[str, Any]:
            return self._data

    async def _fake_get(self, url: str, *args, **kwargs):  # type: ignore[no-untyped-def]
        if url == "https://idp.k1.local/.well-known/openid-configuration":
            return _MockResponse({"jwks_uri": "https://idp.k1.local/jwks.json"})
        if url == "https://idp.k1.local/jwks.json":
            return _MockResponse(jwks_payload)
        raise AssertionError(f"Unexpected OIDC fetch URL: {url}")

    monkeypatch.setattr(httpx.AsyncClient, "get", _fake_get)

    settings = _base_settings(
        auth_mode="oidc",
        oidc_issuer="https://idp.k1.local",
        oidc_audience="orch-oidc-k1",
        jwt_require_jti=True,
    )
    app = create_app()
    app.dependency_overrides[get_settings] = lambda: settings

    now = int(time.time())
    oidc_tok = jwt.encode(
        {
            "sub": "oidc-user-1",
            "roles": ["operator"],
            "tenant_id": "tenant-oidc",
            "iss": "https://idp.k1.local",
            "aud": "orch-oidc-k1",
            "jti": "oidc-jti-1",
            "iat": now - 5,
            "nbf": now - 5,
            "exp": now + 300,
        },
        priv_key,
        algorithm="RS256",
        headers={"kid": "oidc-k1-kid"},
    )

    with TestClient(app) as client:
        # Cookie auth accepted initially
        r_ok = client.get("/api/v1/mcp/tools", cookies={settings.auth_cookie_name: oidc_tok})
        assert r_ok.status_code == 200

        # Revoke via cookie
        r_rev = client.post(
            "/api/v1/auth/revoke",
            cookies={settings.auth_cookie_name: oidc_tok},
        )
        assert r_rev.status_code == 200

        # Rejected via BOTH Bearer and Cookie
        assert (
            client.get(
                "/api/v1/mcp/tools", headers={"Authorization": f"Bearer {oidc_tok}"}
            ).status_code
            == 401
        )
        assert (
            client.get(
                "/api/v1/mcp/tools", cookies={settings.auth_cookie_name: oidc_tok}
            ).status_code
            == 401
        )


# ---------------------------------------------------------------------------
# 2. Adversarial Rate Limiting & Proxy Trust Tests
# ---------------------------------------------------------------------------


@pytest.mark.unit
def test_trusted_proxy_ipv4_mapped_ipv6_and_malformed_xff_handling() -> None:
    """Verify IPv4-mapped IPv6 proxy matching and fail-safe handling of corrupted XFF hops."""

    def _req(peer: str, xff: Optional[str]) -> Request:
        headers = [(b"x-forwarded-for", xff.encode())] if xff else []
        return Request(
            {
                "type": "http",
                "method": "GET",
                "path": "/api/v1/mcp/tools",
                "headers": headers,
                "client": (peer, 9999),
            }
        )

    # Dual-stack IPv4-mapped IPv6 trusted proxy matches IPv4 CIDR
    assert (
        extract_client_ip(_req("::ffff:10.0.1.5", "198.51.100.77, ::ffff:10.0.2.8"), ["10.0.0.0/8"])
        == "198.51.100.77"
    )

    # Corrupted right-hand XFF entry aborts walk to normalized peer IP (blocks left-spoof)
    assert (
        extract_client_ip(_req("::ffff:10.0.1.5", "198.51.100.77, not-an-ip"), ["10.0.0.0/8"])
        == "10.0.1.5"
    )


@pytest.mark.api
def test_rate_limit_unauth_forged_operator_and_admin_multiplier_same_ip() -> None:
    """Verify unauth IP limits, forged-JWT throttling, GET vs POST knowledge, and Admin 2x quota."""
    settings = _base_settings(
        rate_limit_default_requests=6,
        rate_limit_orchestration_requests=2,
        rate_limit_upload_requests=2,
        rate_limit_admin_multiplier=2.0,
    )
    app = create_app()
    app.dependency_overrides[get_settings] = lambda: settings

    op_tok = _mint_hs256(user_id="op-single-ip", roles=["operator"], jti="jti-op-sip")
    admin_tok = _mint_hs256(user_id="admin-single-ip", roles=["admin"], jti="jti-adm-sip")

    with TestClient(app) as client:
        # A) Unauthenticated requests (no token) hit IP limit = 2 -> 3rd gets 429 from middleware
        u1 = client.post("/api/v1/orchestration/run", json={"task": "unauth 1"})
        u2 = client.post("/api/v1/orchestration/run", json={"task": "unauth 2"})
        u3 = client.post("/api/v1/orchestration/run", json={"task": "unauth 3"})
        assert [u1.status_code, u2.status_code, u3.status_code] == [401, 401, 429]
        assert int(u3.headers["X-RateLimit-Limit"]) == 2
        assert u3.headers["X-RateLimit-Remaining"] == "0"

        # B) Forged JWTs (on upload POST, limit=2) share unauth IP bucket and hit 429 on #3
        f1 = client.post(
            "/api/v1/knowledge/documents",
            json={"content": "x", "filename": "f.txt"},
            headers={"Authorization": "Bearer forged.jwt.token"},
        )
        f2 = client.post(
            "/api/v1/knowledge/documents",
            json={"content": "x", "filename": "f.txt"},
            headers={"Authorization": "Bearer forged.jwt.token"},
        )
        f3 = client.post(
            "/api/v1/knowledge/documents",
            json={"content": "x", "filename": "f.txt"},
            headers={"Authorization": "Bearer forged.jwt.token"},
        )
        assert [f1.status_code, f2.status_code, f3.status_code] == [401, 401, 429]

        # C) Operator hits 200 x2, 429 on #3 (not doubled by middleware!) and sees headers on 200
        op_codes = [
            client.post(
                "/api/v1/orchestration/run",
                json={"task": f"op {i}"},
                headers={"Authorization": f"Bearer {op_tok}"},
            )
            for i in range(3)
        ]
        assert [r.status_code for r in op_codes] == [200, 200, 429]
        assert op_codes[0].headers["X-RateLimit-Limit"] == "2"
        assert op_codes[0].headers["X-RateLimit-Remaining"] == "1"
        assert op_codes[1].headers["X-RateLimit-Remaining"] == "0"

    # D) Fresh app/storage on single IP for Admin: 2x multiplier grants all 4/4 requests, #5 -> 429
    clear_auth_caches()
    with TestClient(app) as client:
        adm_resps = [
            client.post(
                "/api/v1/knowledge/documents",
                json={"content": f"doc {i}", "filename": f"a{i}.txt"},
                headers={"Authorization": f"Bearer {admin_tok}"},
            )
            for i in range(5)
        ]
        assert [r.status_code for r in adm_resps] == [201, 201, 201, 201, 429]
        assert adm_resps[0].headers["X-RateLimit-Limit"] == "4"
        assert adm_resps[0].headers["X-RateLimit-Remaining"] == "3"

        # E) GET /api/v1/knowledge/documents uses global tier, NOT exhausted upload tier!
        r_list = client.get(
            "/api/v1/knowledge/documents",
            headers={"Authorization": f"Bearer {admin_tok}"},
        )
        assert r_list.status_code == 200


# ---------------------------------------------------------------------------
# 3. Local RESP2 Multi-Instance Simulation & Failure Injection Tests
# ---------------------------------------------------------------------------


@pytest.mark.unit
async def test_redis_multi_instance_atomic_concurrency_via_local_resp2_double() -> None:
    """Simulate two separate API app instances sharing one stateful local RESP2 test server."""
    kv: Dict[str, Tuple[str, float]] = {}
    counters: Dict[str, Tuple[int, float]] = {}
    state_lock = asyncio.Lock()

    async def _handle(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            while True:
                line = await reader.readline()
                if not line:
                    break
                if not line.startswith(b"*"):
                    continue
                argc = int(line[1:-2])
                args: List[str] = []
                for _ in range(argc):
                    sz = int((await reader.readline())[1:-2])
                    args.append((await reader.readexactly(sz + 2))[:-2].decode("utf-8"))
                cmd = args[0].upper()
                async with state_lock:
                    now = time.monotonic()
                    if cmd == "SET":
                        ttl = int(args[4]) if len(args) >= 5 and args[3].upper() == "EX" else 60
                        kv[args[1]] = (args[2], now + ttl)
                        writer.write(b"+OK\r\n")
                    elif cmd == "EXISTS":
                        item = kv.get(args[1])
                        alive = item is not None and item[1] > now
                        writer.write(f":{1 if alive else 0}\r\n".encode("ascii"))
                    elif cmd == "EVAL":
                        bkey = args[3]
                        win = int(args[4])
                        entry = counters.get(bkey)
                        if entry is None or entry[1] <= now:
                            counters[bkey] = (1, now + win)
                            c, ttl_left = 1, win
                        else:
                            c = entry[0] + 1
                            counters[bkey] = (c, entry[1])
                            ttl_left = max(1, int(entry[1] - now) + 1)
                        writer.write(f"*2\r\n:{c}\r\n:{ttl_left}\r\n".encode("ascii"))
                    elif cmd == "PING":
                        writer.write(b"+PONG\r\n")
                    else:
                        writer.write(b"-ERR unsupported\r\n")
                await writer.drain()
        finally:
            writer.close()

    server = await asyncio.start_server(_handle, "127.0.0.1", 0)
    port = int(server.sockets[0].getsockname()[1])
    try:
        s1 = _base_settings(
            security_storage_backend="redis",
            redis_url=f"redis://127.0.0.1:{port}/0",
            rate_limit_default_requests=5,
        )
        s2 = _base_settings(
            security_storage_backend="redis",
            redis_url=f"redis://127.0.0.1:{port}/0",
            rate_limit_default_requests=5,
        )
        # Two independent stores/validators/limiters representing two containers
        store_a = RedisSecurityStore(s1.redis_url, timeout_seconds=1.0)
        store_b = RedisSecurityStore(s2.redis_url, timeout_seconds=1.0)

        from src.app.auth.revocation import TokenRevocationService
        from src.app.security.rate_limit import RateLimiterService

        rev_a = TokenRevocationService(store_a, s1)
        rev_b = TokenRevocationService(store_b, s2)
        lim_a = RateLimiterService(store_a, s1)
        lim_b = RateLimiterService(store_b, s2)

        # Revocation written on instance A immediately visible on instance B
        await rev_a.revoke_token(
            jti="cross-inst-1",
            issuer="https://phase-k1.local",
            exp=int(time.time()) + 60,
        )
        assert (
            await rev_b.is_token_revoked(
                jti="cross-inst-1", issuer="https://phase-k1.local", raw_token="x"
            )
            is True
        )

        # 10 concurrent checks split evenly across instances A and B -> exact 5 allow / 5 deny
        req = Request({"type": "http", "method": "GET", "path": "/api/v1/mcp/tools", "headers": []})
        decisions = await asyncio.gather(
            *(
                (lim_a if i % 2 == 0 else lim_b).check_request(req, user_id="shared-user")
                for i in range(10)
            )
        )
        assert sum(1 for d in decisions if d.allowed) == 5
        assert sum(1 for d in decisions if not d.allowed) == 5
    finally:
        server.close()
        await server.wait_closed()


@pytest.mark.unit
@pytest.mark.parametrize(
    "raw_reply,operation",
    [
        (b"*2\r\n$3\r\nbad\r\n:60\r\n", "increment_window"),
        (b"+OK\r\n", "increment_window"),
        (b":not_an_int\r\n", "is_revoked"),
        (b"+WRONG_TYPE\r\n", "is_revoked"),
        (b"-ERR READONLY You can't write against a read only replica\r\n", "set_revoked"),
        (b"TRUNCATED_NO_CRLF\n", "ping"),
    ],
)
async def test_redis_malformed_responses_raise_security_storage_error(
    raw_reply: bytes, operation: str
) -> None:
    """Malformed/error RESP2 frames must always normalize to SecurityStorageError."""

    async def _bad_handler(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        await reader.read(256)
        writer.write(raw_reply)
        await writer.drain()
        writer.close()

    server = await asyncio.start_server(_bad_handler, "127.0.0.1", 0)
    port = int(server.sockets[0].getsockname()[1])
    try:
        store = RedisSecurityStore(f"redis://127.0.0.1:{port}/0", timeout_seconds=0.5)
        with pytest.raises(SecurityStorageError):
            if operation == "increment_window":
                await store.increment_window("rl:global:ip:1", 60)
            elif operation == "is_revoked":
                await store.is_revoked("revoked:abc")
            elif operation == "set_revoked":
                await store.set_revoked("revoked:abc", 60)
            else:
                await store.ping()
    finally:
        server.close()
        await server.wait_closed()


@pytest.mark.unit
async def test_redis_operation_timeout_triggers_fail_closed_policy() -> None:
    """Stalled Redis server exceeding timeout must raise SecurityStorageError and fail closed."""

    async def _stalling_handler(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        await asyncio.sleep(1.5)
        writer.close()

    server = await asyncio.start_server(_stalling_handler, "127.0.0.1", 0)
    port = int(server.sockets[0].getsockname()[1])
    try:
        settings = _base_settings(
            security_storage_backend="redis",
            redis_url=f"redis://127.0.0.1:{port}/0",
            security_redis_timeout_seconds=0.25,
            revocation_fail_closed=True,
            rate_limit_fail_closed=True,
        )
        validator = OIDCJWTValidator(settings)
        tok = _mint_hs256(jti="jti-timeout")

        start = time.monotonic()
        with pytest.raises(AuthenticationError, match="unavailable"):
            await validator.validate_token(tok)
        elapsed = time.monotonic() - start
        assert elapsed < 1.2

        # Concurrent requests during timeout fail cleanly with SecurityStorageError / fail-closed
        limiter = get_rate_limiter(settings)
        req = Request({"type": "http", "method": "GET", "path": "/api/v1/mcp/tools", "headers": []})
        decisions = await asyncio.gather(
            *(limiter.check_request(req, user_id="u-to") for _ in range(5))
        )
        assert all((not d.allowed) and d.storage_error for d in decisions)
    finally:
        server.close()
        await server.wait_closed()


@pytest.mark.api
async def test_http_failure_injection_revocation_write_and_rate_limit_outages() -> None:
    """Verify HTTP 503 on revocation write & fail-closed limiter outages, and 503-free open mode."""
    # 1) Fail-closed rate limit outage -> HTTP 503 + Retry-After (never silent allow!)
    settings_closed = _base_settings(rate_limit_fail_closed=True)
    app = create_app()
    app.dependency_overrides[get_settings] = lambda: settings_closed

    broken = AsyncMock()
    broken.backend_name = "postgres"
    broken.increment_window = AsyncMock(side_effect=SecurityStorageError("DB pool exhausted"))
    broken.set_revoked = AsyncMock(side_effect=SecurityStorageError("DB write timeout"))
    broken.is_revoked = AsyncMock(return_value=False)

    tok = _mint_hs256(user_id="op-outage", roles=["operator"], jti="jti-outage")
    async with app.router.lifespan_context(app):
        get_rate_limiter(settings_closed).storage = broken
        get_revocation_service(settings_closed).storage = broken

        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            r_rl = await client.get(
                "/api/v1/mcp/tools",
                headers={"Authorization": f"Bearer {tok}"},
            )
            assert r_rl.status_code == 503
            assert int(r_rl.headers["Retry-After"]) >= 1
            assert "unavailable" in r_rl.json()["detail"].lower()

    # 2) Revocation write outage on /api/v1/auth/revoke (with rate limit open) -> 503 + metric
    clear_auth_caches()
    settings_open_rl = _base_settings(rate_limit_fail_closed=False, revocation_fail_closed=True)
    app2 = create_app()
    app2.dependency_overrides[get_settings] = lambda: settings_open_rl

    async with app2.router.lifespan_context(app2):
        init_telemetry(settings_open_rl)
        try:
            get_rate_limiter(settings_open_rl).storage = broken
            get_revocation_service(settings_open_rl).storage = broken

            transport2 = httpx.ASGITransport(app=app2)
            async with httpx.AsyncClient(transport=transport2, base_url="http://test") as client2:
                r_rev_err = await client2.post(
                    "/api/v1/auth/revoke",
                    headers={"Authorization": f"Bearer {tok}"},
                )
                assert r_rev_err.status_code == 503

            metrics = get_in_memory_metrics()
            assert metrics is not None
            metrics_blob = metrics.to_json()
            assert "security_storage_errors" in metrics_blob
            assert "revocation_write" in metrics_blob
        finally:
            shutdown_telemetry()


# ---------------------------------------------------------------------------
# 4. PostgreSQL Security Storage Contract & Failure Tests (Local Pool Double)
# ---------------------------------------------------------------------------


@pytest.mark.unit
async def test_postgres_security_store_single_statement_sql_indexes_cleanup_and_failures() -> None:
    """Verify PostgresSecurityStore SQL discipline, DDL indexes, cleanup, and timeouts."""

    class _FakeCursor:
        def __init__(self, row=None, rowcount: int = 0) -> None:
            self._row = row
            self.rowcount = rowcount

        async def fetchone(self):
            return self._row

    class _FakeConn:
        def __init__(self, state: Dict[str, Any]) -> None:
            self.state = state

        async def execute(self, sql: str, params: tuple = ()):
            # Enforce psycopg Extended Query Protocol rule: single statement per execute
            statements = [s.strip() for s in sql.split(";") if s.strip()]
            assert len(statements) == 1, f"Multi-statement SQL forbidden: {sql}"
            normalized = " ".join(statements[0].split())
            self.state["sql_log"].append(normalized)

            if self.state.get("stall_seconds", 0) > 0:
                await asyncio.sleep(self.state["stall_seconds"])
            if self.state.get("fail_tx"):
                raise RuntimeError("deadlock detected")

            if normalized.startswith("CREATE TABLE IF NOT EXISTS revoked_tokens"):
                self.state["tables"].add("revoked_tokens")
                return _FakeCursor()
            if normalized.startswith("CREATE INDEX IF NOT EXISTS idx_revoked_tokens_expires_at"):
                self.state["indexes"].add("idx_revoked_tokens_expires_at")
                return _FakeCursor()
            if normalized.startswith("CREATE TABLE IF NOT EXISTS rate_limit_counters"):
                self.state["tables"].add("rate_limit_counters")
                return _FakeCursor()
            if normalized.startswith("CREATE INDEX IF NOT EXISTS idx_rate_limit_counters_reset_at"):
                self.state["indexes"].add("idx_rate_limit_counters_reset_at")
                return _FakeCursor()
            if normalized == "SELECT 1":
                return _FakeCursor(row=(1,))
            if normalized.startswith("INSERT INTO revoked_tokens"):
                key, ttl = params
                self.state["revoked"][key] = time.time() + int(ttl)
                return _FakeCursor(rowcount=1)
            if normalized.startswith("SELECT 1 FROM revoked_tokens"):
                key = params[0]
                exp = self.state["revoked"].get(key)
                alive = exp is not None and exp > time.time()
                return _FakeCursor(row=(1,) if alive else None)
            if normalized.startswith("INSERT INTO rate_limit_counters"):
                key, win, _win2 = params
                entry = self.state["counters"].get(key)
                now = time.time()
                if entry is None or entry[1] <= now:
                    c, reset = 1, now + int(win)
                else:
                    c, reset = entry[0] + 1, entry[1]
                self.state["counters"][key] = (c, reset)
                return _FakeCursor(row=(c, max(1, int(reset - now) + 1)))
            if normalized.startswith("DELETE FROM revoked_tokens"):
                now = time.time()
                dead = [k for k, exp in self.state["revoked"].items() if exp <= now]
                for k in dead:
                    del self.state["revoked"][k]
                return _FakeCursor(rowcount=len(dead))
            if normalized.startswith("DELETE FROM rate_limit_counters"):
                now = time.time()
                dead = [k for k, (_, exp) in self.state["counters"].items() if exp <= now]
                for k in dead:
                    del self.state["counters"][k]
                return _FakeCursor(rowcount=len(dead))
            raise AssertionError(f"Unhandled SQL: {normalized}")

    class _ConnCtx:
        def __init__(self, state: Dict[str, Any]) -> None:
            self.state = state

        async def __aenter__(self):
            return _FakeConn(self.state)

        async def __aexit__(self, exc_type, exc, tb):
            return False

    class _FakePool:
        def __init__(self, state: Dict[str, Any]) -> None:
            self.state = state

        def connection(self, timeout: float = 3.0):
            return _ConnCtx(self.state)

    state: Dict[str, Any] = {
        "tables": set(),
        "indexes": set(),
        "revoked": {},
        "counters": {},
        "sql_log": [],
        "fail_tx": False,
        "stall_seconds": 0.0,
    }
    pool = _FakePool(state)
    store = PostgresSecurityStore(timeout_seconds=0.35)

    # Uninitialized pool raises cleanly
    with pytest.raises(SecurityStorageError, match="not initialized"):
        await store.is_revoked("revoked:missing")

    set_connection_pool(pool)
    assert await store.ping() is True

    # Concurrent cold-start init + writes
    await asyncio.gather(
        store.set_revoked("revoked:k1", 60),
        store.set_revoked("revoked:k2", 60),
        store.increment_window("rl:global:ip:p1", 60),
        store.increment_window("rl:global:ip:p1", 60),
    )
    assert state["tables"] == {"revoked_tokens", "rate_limit_counters"}
    assert state["indexes"] == {"idx_revoked_tokens_expires_at", "idx_rate_limit_counters_reset_at"}
    assert await store.is_revoked("revoked:k1") is True

    # Expired cleanup works cleanly
    state["revoked"]["revoked:expired"] = time.time() - 5
    state["counters"]["rl:expired"] = (3, time.time() - 5)
    rev_del, rl_del = await store.cleanup_expired()
    assert (rev_del, rl_del) == (1, 1)

    # Transaction failure normalizes to SecurityStorageError
    state["fail_tx"] = True
    with pytest.raises(SecurityStorageError):
        await store.increment_window("rl:global:ip:err", 60)
    state["fail_tx"] = False

    # Slow hung SQL query aborts at timeout_seconds with SecurityStorageError
    state["stall_seconds"] = 1.0
    with pytest.raises(SecurityStorageError):
        await store.is_revoked("revoked:k1")


@pytest.mark.unit
def test_production_startup_validates_security_storage_dependencies() -> None:
    """Production startup must reject invalid redis/postgres security storage configurations."""
    s_no_redis = Settings(
        _env_file=None,
        app_env="production",
        auth_mode="jwt",
        jwt_secret_key=TEST_SECRET,
        checkpoint_backend="memory",
        security_storage_backend="redis",
        redis_url="",
    )
    with pytest.raises(RuntimeError, match="REDIS_URL"):
        s_no_redis.validate_production_startup()

    s_pg_mismatch = Settings(
        _env_file=None,
        app_env="production",
        auth_mode="jwt",
        jwt_secret_key=TEST_SECRET,
        checkpoint_backend="memory",
        security_storage_backend="postgres",
    )
    with pytest.raises(RuntimeError, match="CHECKPOINT_BACKEND"):
        s_pg_mismatch.validate_production_startup()
