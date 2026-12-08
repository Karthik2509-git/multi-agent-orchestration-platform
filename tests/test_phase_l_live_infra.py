"""Phase L live infrastructure integration tests (PostgreSQL 16, Redis 7, Multi-Instance HTTP).

Run explicitly against live Docker services via:
    PHASE_L_LIVE_INFRA=1 pytest tests/test_phase_l_live_infra.py -v

Skipped during offline unit/API runs so non-Docker environments remain deterministic.
"""

from __future__ import annotations

import asyncio
import os
import socket
import subprocess
import sys
import time
from typing import Dict, List

import httpx
import jwt
import pytest

from src.app.auth import clear_auth_caches
from src.app.core.config import Settings
from src.app.memory.working_memory import (
    close_checkpointer,
    get_connection_pool,
    init_checkpointer,
    reset_checkpointer,
)
from src.app.security import PostgresSecurityStore, RedisSecurityStore, SecurityStorageError

LIVE_ENABLED = os.getenv("PHASE_L_LIVE_INFRA") == "1"
PG_HOST = os.getenv("PHASE_L_PG_HOST", "127.0.0.1")
PG_PORT = int(os.getenv("PHASE_L_PG_PORT", "15432"))
PG_DB = os.getenv("PHASE_L_PG_DB", "orchestrator_phase_l")
PG_USER = os.getenv("PHASE_L_PG_USER", "postgres")
PG_PASSWORD = os.getenv("PHASE_L_PG_PASSWORD", "phase_l_pg_secret_password")
REDIS_URL = os.getenv("PHASE_L_REDIS_URL", "redis://:phase_l_redis_secret_pw@127.0.0.1:16379/1")
REDIS_HOST = os.getenv("PHASE_L_REDIS_HOST", "127.0.0.1")
REDIS_PORT = int(os.getenv("PHASE_L_REDIS_PORT", "16379"))
JWT_SECRET = "phase-l-live-infra-jwt-signing-key-32c!"

pytestmark = pytest.mark.skipif(
    not LIVE_ENABLED,
    reason="Live Phase L infrastructure tests require PHASE_L_LIVE_INFRA=1",
)


def _mint_jwt(
    *,
    sub: str = "live-user",
    roles: List[str] | None = None,
    jti: str = "live-jti-1",
    exp_offset: int = 300,
) -> str:
    now = int(time.time())
    return jwt.encode(
        {
            "sub": sub,
            "roles": roles or ["operator"],
            "tenant_id": "tenant-live",
            "iss": "https://phase-l.local",
            "aud": "phase-l-api",
            "jti": jti,
            "iat": now - 5,
            "nbf": now - 5,
            "exp": now + exp_offset,
        },
        JWT_SECRET,
        algorithm="HS256",
    )


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


async def _wait_for_http(url: str, timeout: float = 20.0) -> httpx.Response:
    deadline = time.monotonic() + timeout
    last_exc: Exception | None = None
    async with httpx.AsyncClient(timeout=3.0) as client:
        while time.monotonic() < deadline:
            try:
                resp = await client.get(url)
                if resp.status_code in (200, 503):
                    return resp
            except Exception as exc:
                last_exc = exc
            await asyncio.sleep(0.25)
    raise AssertionError(f"Server at {url} did not become ready: {last_exc}")


@pytest.mark.service_backed
def test_live_postgresql16_security_storage_lifecycle() -> None:
    """Verify schema, indexes, revocation TTL, atomic concurrency, rollback, cleanup, and pool."""

    async def _run() -> None:
        reset_checkpointer()
        settings = Settings(
            app_env="testing",
            checkpoint_backend="postgres",
            postgres_server=PG_HOST,
            postgres_port=PG_PORT,
            postgres_db=PG_DB,
            postgres_user=PG_USER,
            postgres_password=PG_PASSWORD,
            llm_provider="mock",
        )
        await init_checkpointer(settings)
        try:
            pool = get_connection_pool()
            assert pool is not None

            store = PostgresSecurityStore(settings=settings, timeout_seconds=3.0)
            assert await store.ping() is True

            rev_key = f"revoked:live-pg-{int(time.time() * 1000)}"
            exp_key = f"{rev_key}:short"
            rl_key = f"rl:live:pg:{int(time.time() * 1000)}"

            # 1) Revocation write + read + actual expiration in Postgres
            await store.set_revoked(rev_key, 60)
            assert await store.is_revoked(rev_key) is True

            await store.set_revoked(exp_key, 1)
            assert await store.is_revoked(exp_key) is True
            await asyncio.sleep(1.3)
            assert await store.is_revoked(exp_key) is False

            # 2) Inspect real tables & indexes in pg_tables / pg_indexes
            async with pool.connection() as conn:
                cur_tbl = await conn.execute(
                    """
                    SELECT tablename FROM pg_tables
                    WHERE schemaname = 'public'
                      AND tablename IN ('revoked_tokens', 'rate_limit_counters')
                    ORDER BY tablename
                    """
                )
                tables = [r[0] for r in await cur_tbl.fetchall()]
                assert tables == ["rate_limit_counters", "revoked_tokens"]

                cur_idx = await conn.execute(
                    """
                    SELECT indexname FROM pg_indexes
                    WHERE schemaname = 'public'
                      AND indexname IN (
                          'idx_revoked_tokens_expires_at',
                          'idx_rate_limit_counters_reset_at'
                      )
                    ORDER BY indexname
                    """
                )
                indexes = [r[0] for r in await cur_idx.fetchall()]
                assert indexes == [
                    "idx_rate_limit_counters_reset_at",
                    "idx_revoked_tokens_expires_at",
                ]

            # 3) Atomic concurrent rate-limit counter updates
            results = await asyncio.gather(*(store.increment_window(rl_key, 30) for _ in range(12)))
            counts = sorted(c for c, _ in results)
            assert counts == list(range(1, 13))

            # 4) Transaction rollback & recovery (failed SQL does not poison subsequent queries)
            async with pool.connection() as conn:
                with pytest.raises(Exception):
                    async with conn.transaction():
                        await conn.execute(
                            "INSERT INTO revoked_tokens VALUES ('tx-rollback', NOW())"
                        )
                        await conn.execute("SELECT * FROM non_existent_table_for_rollback_test")
            assert await store.is_revoked("tx-rollback") is False
            assert await store.is_revoked(rev_key) is True

            # 5) Insert expired rows directly and confirm cleanup_expired() removes them
            async with pool.connection() as conn:
                await conn.execute(
                    """
                    INSERT INTO revoked_tokens (token_key, expires_at)
                    VALUES ('revoked:pg-cleanup-test', NOW() - interval '10 seconds')
                    ON CONFLICT (token_key) DO UPDATE SET expires_at = EXCLUDED.expires_at
                    """
                )
                await conn.execute(
                    """
                    INSERT INTO rate_limit_counters (bucket_key, hit_count, reset_at)
                    VALUES ('rl:pg-cleanup-test', 5, NOW() - interval '10 seconds')
                    ON CONFLICT (bucket_key) DO UPDATE SET reset_at = EXCLUDED.reset_at
                    """
                )
            rev_del, rl_del = await store.cleanup_expired()
            assert rev_del >= 1
            assert rl_del >= 1

            # 6) Pool shutdown raises SecurityStorageError, reconnection restores normal ops
            await close_checkpointer()
            with pytest.raises(SecurityStorageError, match="not initialized"):
                await store.is_revoked(rev_key)

            await init_checkpointer(settings)
            assert await store.is_revoked(rev_key) is True
        finally:
            await close_checkpointer()
            reset_checkpointer()

    loop_factory = asyncio.SelectorEventLoop if sys.platform == "win32" else None
    asyncio.run(_run(), loop_factory=loop_factory)


@pytest.mark.service_backed
async def test_live_redis7_security_storage_auth_lua_ttl_and_errors() -> None:
    """Verify live Redis 7 AUTH, PING, SELECT, SET EX, EXISTS, Lua concurrency, and TTL healing."""
    store = RedisSecurityStore(REDIS_URL, timeout_seconds=2.0)
    assert await store.ping() is True

    prefix = f"phase-l-redis-{int(time.time() * 1000)}"
    rev_key = f"revoked:{prefix}"
    exp_key = f"revoked:{prefix}:short"
    rl_key = f"rl:live:redis:{prefix}"
    no_ttl_key = f"rl:live:redis:{prefix}:notl"

    # 1) Wrong password rejected; unreachable port rejected; TLS mismatch on plain port rejected
    bad_auth_store = RedisSecurityStore(
        f"redis://:wrong-password@{REDIS_HOST}:{REDIS_PORT}/1",
        timeout_seconds=1.0,
    )
    with pytest.raises(SecurityStorageError, match="NOAUTH|WRONGPASS|ERR|invalid|Redis error"):
        await bad_auth_store.ping()

    bad_port_store = RedisSecurityStore(f"redis://{REDIS_HOST}:16399/1", timeout_seconds=0.5)
    with pytest.raises(SecurityStorageError):
        await bad_port_store.ping()

    bad_tls_store = RedisSecurityStore(
        f"rediss://:phase_l_redis_secret_pw@{REDIS_HOST}:{REDIS_PORT}/1",
        timeout_seconds=0.8,
    )
    with pytest.raises(SecurityStorageError):
        await bad_tls_store.ping()

    # 2) SET EX + EXISTS + real TTL expiration
    await store.set_revoked(rev_key, 30)
    assert await store.is_revoked(rev_key) is True

    await store.set_revoked(exp_key, 1)
    assert await store.is_revoked(exp_key) is True
    await asyncio.sleep(1.3)
    assert await store.is_revoked(exp_key) is False

    # 3) Atomic concurrent Lua rate-limit updates against live Redis 7
    results = await asyncio.gather(*(store.increment_window(rl_key, 30) for _ in range(15)))
    counts = sorted(c for c, _ in results)
    ttls = [t for _, t in results]
    assert counts == list(range(1, 16))
    assert all(1 <= t <= 30 for t in ttls)

    # 4) TTL recovery: create key without EXPIRE (TTL == -1), verify increment_window heals TTL
    await store._execute_pipeline([("DEL", no_ttl_key), ("INCR", no_ttl_key)])
    pre_ttl = (await store._execute_pipeline([("TTL", no_ttl_key)]))[0]
    assert pre_ttl == -1

    healed_count, healed_ttl = await store.increment_window(no_ttl_key, 10)
    assert healed_count == 2
    assert 1 <= healed_ttl <= 10
    post_ttl = int((await store._execute_pipeline([("TTL", no_ttl_key)]))[0])
    assert 1 <= post_ttl <= 10


@pytest.mark.service_backed
async def test_live_multi_instance_http_revocation_ratelimit_and_expiry() -> None:
    """Run two live Uvicorn OS processes sharing live Redis 7 and verify cross-instance controls."""
    clear_auth_caches()
    port_a = _free_port()
    port_b = _free_port()
    shared_redis = f"redis://:phase_l_redis_secret_pw@{REDIS_HOST}:{REDIS_PORT}/2"

    # Flush only DB 2 (dedicated ephemeral multi-instance DB) before running deterministic test
    admin_store = RedisSecurityStore(shared_redis, timeout_seconds=2.0)
    await admin_store._execute_pipeline([("FLUSHDB",)])

    base_env: Dict[str, str] = os.environ.copy()
    base_env.update(
        {
            "APP_ENV": "testing",
            "CHECKPOINT_BACKEND": "memory",
            "LLM_PROVIDER": "mock",
            "AUTH_MODE": "jwt",
            "JWT_SECRET_KEY": JWT_SECRET,
            "JWT_ISSUER": "https://phase-l.local",
            "JWT_AUDIENCE": "phase-l-api",
            "JWT_REQUIRE_JTI": "true",
            "REVOCATION_ENABLED": "true",
            "REVOCATION_FAIL_CLOSED": "true",
            "SECURITY_STORAGE_BACKEND": "redis",
            "REDIS_URL": shared_redis,
            "RATE_LIMIT_ENABLED": "true",
            "RATE_LIMIT_WINDOW_SECONDS": "60",
            "RATE_LIMIT_DEFAULT_REQUESTS": "6",
            "RATE_LIMIT_ORCHESTRATION_REQUESTS": "6",
            "RATE_LIMIT_AUTH_REQUESTS": "10",
            "RATE_LIMIT_ADMIN_MULTIPLIER": "2.0",
            "RATE_LIMIT_FAIL_CLOSED": "false",
            "TELEMETRY_ENABLED": "true",
            "TELEMETRY_EXPORTER": "none",
        }
    )

    proc_a = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "uvicorn",
            "src.app.main:app",
            "--host",
            "127.0.0.1",
            "--port",
            str(port_a),
            "--log-level",
            "warning",
        ],
        env=base_env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    proc_b = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "uvicorn",
            "src.app.main:app",
            "--host",
            "127.0.0.1",
            "--port",
            str(port_b),
            "--log-level",
            "warning",
        ],
        env=base_env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )

    url_a = f"http://127.0.0.1:{port_a}"
    url_b = f"http://127.0.0.1:{port_b}"

    try:
        r_ha = await _wait_for_http(f"{url_a}/api/v1/health")
        r_hb = await _wait_for_http(f"{url_b}/api/v1/health")
        assert r_ha.status_code == 200
        assert r_hb.status_code == 200

        op_tok = _mint_jwt(sub="multi-op-1", roles=["operator"], jti="live-jti-op-1")
        short_rev_tok = _mint_jwt(
            sub="multi-op-exp", roles=["operator"], jti="live-jti-exp-test", exp_offset=300
        )
        admin_tok = _mint_jwt(sub="multi-admin", roles=["admin"], jti="live-jti-admin")

        async with httpx.AsyncClient(timeout=5.0) as client:
            # 1) Token works on both instances before revocation
            assert (
                await client.get(
                    f"{url_a}/api/v1/mcp/tools",
                    headers={"Authorization": f"Bearer {op_tok}"},
                )
            ).status_code == 200
            assert (
                await client.get(
                    f"{url_b}/api/v1/mcp/tools",
                    headers={"Authorization": f"Bearer {op_tok}"},
                )
            ).status_code == 200

            # 2) Revoke on Instance A -> immediately rejected 401 on Instance B
            r_rev = await client.post(
                f"{url_a}/api/v1/auth/revoke",
                headers={"Authorization": f"Bearer {op_tok}"},
            )
            assert r_rev.status_code == 200
            r_b_after = await client.get(
                f"{url_b}/api/v1/mcp/tools",
                headers={"Authorization": f"Bearer {op_tok}"},
            )
            assert r_b_after.status_code == 401

            # 3) Revoked with 1s TTL stops blocking after expiry without manual cleanup
            r_short_rev = await client.post(
                f"{url_a}/api/v1/auth/revoke",
                json={"jti": "live-jti-exp-test", "exp": int(time.time()) + 1},
                headers={"Authorization": f"Bearer {admin_tok}"},
            )
            assert r_short_rev.status_code == 200
            assert (
                await client.get(
                    f"{url_b}/api/v1/mcp/tools",
                    headers={"Authorization": f"Bearer {short_rev_tok}"},
                )
            ).status_code == 401

            await asyncio.sleep(1.5)
            # Token itself is valid (exp_offset=300); its 1s revocation record naturally expired
            assert (
                await client.get(
                    f"{url_b}/api/v1/mcp/tools",
                    headers={"Authorization": f"Bearer {short_rev_tok}"},
                )
            ).status_code == 200

            # 4) Concurrent requests split across Instance A & Instance B respect limit=6
            concurrent_user_tok = _mint_jwt(
                sub="multi-burst-user", roles=["operator"], jti="live-jti-burst"
            )
            burst_resps = await asyncio.gather(
                *(
                    client.get(
                        f"{url_a if i % 2 == 0 else url_b}/api/v1/mcp/tools",
                        headers={"Authorization": f"Bearer {concurrent_user_tok}"},
                    )
                    for i in range(10)
                )
            )
            codes = [r.status_code for r in burst_resps]
            assert codes.count(200) == 6
            assert codes.count(429) == 4

            # Verify rate-limit quota incremented across both instances cleanly
            r_more = await client.get(
                f"{url_a}/api/v1/mcp/tools",
                headers={"Authorization": f"Bearer {concurrent_user_tok}"},
            )
            assert r_more.status_code == 429
            assert int(r_more.headers["Retry-After"]) >= 1
    finally:
        for proc in (proc_a, proc_b):
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
        await admin_store._execute_pipeline([("FLUSHDB",)])


@pytest.mark.service_backed
def test_live_multi_instance_postgres16_revocation_and_rate_limit() -> None:
    """Run two live Uvicorn OS processes sharing PostgreSQL 16 and verify cross-instance checks."""

    async def _run() -> None:
        port_a = _free_port()
        port_b = _free_port()
        base_env: Dict[str, str] = os.environ.copy()
        base_env.update(
            {
                "APP_ENV": "testing",
                "CHECKPOINT_BACKEND": "postgres",
                "POSTGRES_SERVER": PG_HOST,
                "POSTGRES_PORT": str(PG_PORT),
                "POSTGRES_DB": PG_DB,
                "POSTGRES_USER": PG_USER,
                "POSTGRES_PASSWORD": PG_PASSWORD,
                "LLM_PROVIDER": "mock",
                "AUTH_MODE": "jwt",
                "JWT_SECRET_KEY": JWT_SECRET,
                "JWT_ISSUER": "https://phase-l.local",
                "JWT_AUDIENCE": "phase-l-api",
                "JWT_REQUIRE_JTI": "true",
                "REVOCATION_ENABLED": "true",
                "REVOCATION_FAIL_CLOSED": "true",
                "SECURITY_STORAGE_BACKEND": "postgres",
                "RATE_LIMIT_ENABLED": "true",
                "RATE_LIMIT_WINDOW_SECONDS": "60",
                "RATE_LIMIT_DEFAULT_REQUESTS": "4",
                "TELEMETRY_ENABLED": "true",
                "TELEMETRY_EXPORTER": "none",
            }
        )

        # Clean tables before run
        reset_checkpointer()
        cfg = Settings(
            **{
                k.lower(): v
                for k, v in base_env.items()
                if k
                in {
                    "CHECKPOINT_BACKEND",
                    "POSTGRES_SERVER",
                    "POSTGRES_PORT",
                    "POSTGRES_DB",
                    "POSTGRES_USER",
                    "POSTGRES_PASSWORD",
                    "LLM_PROVIDER",
                    "APP_ENV",
                }
            }
        )
        await init_checkpointer(cfg)
        try:
            store = PostgresSecurityStore(settings=cfg)
            await store._ensure_tables(get_connection_pool())
            async with get_connection_pool().connection() as conn:
                await conn.execute("TRUNCATE TABLE revoked_tokens, rate_limit_counters")
        finally:
            await close_checkpointer()
            reset_checkpointer()

        def _launch_pg_uvicorn(port: int) -> subprocess.Popen:
            runner = (
                "import asyncio, sys, uvicorn; "
                "from src.app.main import app; "
                f"cfg = uvicorn.Config(app, host='127.0.0.1', port={port}, log_level='warning'); "
                "srv = uvicorn.Server(cfg); "
                "lf = asyncio.SelectorEventLoop if sys.platform == 'win32' else None; "
                "asyncio.run(srv.serve(), loop_factory=lf)"
            )
            return subprocess.Popen(
                [sys.executable, "-c", runner],
                env=base_env,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
            )

        proc_a = _launch_pg_uvicorn(port_a)
        proc_b = _launch_pg_uvicorn(port_b)
        url_a = f"http://127.0.0.1:{port_a}"
        url_b = f"http://127.0.0.1:{port_b}"

        try:
            assert (await _wait_for_http(f"{url_a}/api/v1/health")).status_code == 200
            assert (await _wait_for_http(f"{url_b}/api/v1/health")).status_code == 200

            tok = _mint_jwt(sub="pg-multi-user", roles=["operator"], jti="pg-jti-multi-1")
            burst_tok = _mint_jwt(sub="pg-burst-user", roles=["operator"], jti="pg-jti-burst")

            async with httpx.AsyncClient(timeout=5.0) as client:
                # Revoke on Instance A -> immediately rejected 401 on Instance B
                assert (
                    await client.post(
                        f"{url_a}/api/v1/auth/revoke",
                        headers={"Authorization": f"Bearer {tok}"},
                    )
                ).status_code == 200
                assert (
                    await client.get(
                        f"{url_b}/api/v1/mcp/tools",
                        headers={"Authorization": f"Bearer {tok}"},
                    )
                ).status_code == 401

                # Concurrent limit=4 split across Instance A & B -> exact 4x 200 / 4x 429
                resps = await asyncio.gather(
                    *(
                        client.get(
                            f"{url_a if i % 2 == 0 else url_b}/api/v1/mcp/tools",
                            headers={"Authorization": f"Bearer {burst_tok}"},
                        )
                        for i in range(8)
                    )
                )
                codes = [r.status_code for r in resps]
                assert codes.count(200) == 4
                assert codes.count(429) == 4
        finally:
            for proc in (proc_a, proc_b):
                proc.terminate()
                try:
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    proc.kill()

    loop_factory = asyncio.SelectorEventLoop if sys.platform == "win32" else None
    asyncio.run(_run(), loop_factory=loop_factory)
