"""Shared asynchronous storage abstractions for token revocation and rate limiting.

Supports:
- RedisSecurityStore (async RESP2 TCP client compatible with Redis 7; zero extra deps)
- PostgresSecurityStore (psycopg AsyncConnectionPool using existing PostgreSQL pool)
- InMemorySecurityStore (for local dev/testing; prohibited as production shared store)
"""

from __future__ import annotations

import asyncio
import ssl
import time
import weakref
from abc import ABC, abstractmethod
from typing import Dict, Optional, Tuple
from urllib.parse import unquote, urlsplit

from src.app.core.config import Settings, get_settings
from src.app.core.logging import get_logger
from src.app.memory.working_memory import get_connection_pool

logger = get_logger(__name__)


class SecurityStorageError(RuntimeError):
    """Raised when the configured security storage backend fails or times out."""


class SecurityStorageBackend(ABC):
    """Abstract async storage backend for revocation keys and rate-limit counters."""

    backend_name: str = "unknown"

    @abstractmethod
    async def set_revoked(self, key: str, ttl_seconds: int) -> None:
        """Record a revoked token digest with automatic expiration TTL."""

    @abstractmethod
    async def is_revoked(self, key: str) -> bool:
        """Check whether a token digest is currently revoked."""

    @abstractmethod
    async def increment_window(self, key: str, window_seconds: int) -> Tuple[int, int]:
        """Atomically increment fixed-window counter and return (count, retry_after_seconds)."""

    async def ping(self) -> bool:
        """Optional health ping for diagnostics."""
        return True

    async def close(self) -> None:
        """Release any held resources."""
        return None


class InMemorySecurityStore(SecurityStorageBackend):
    """Process-local async store for deterministic unit/API testing and local dev."""

    backend_name = "memory"

    def __init__(self) -> None:
        self._lock = asyncio.Lock()
        self._revoked: Dict[str, float] = {}
        self._windows: Dict[str, Tuple[int, float]] = {}

    def _purge_expired_locked(self, now: float) -> None:
        expired_rev = [k for k, exp in self._revoked.items() if exp <= now]
        for k in expired_rev:
            del self._revoked[k]
        expired_win = [k for k, (_, reset_at) in self._windows.items() if reset_at <= now]
        for k in expired_win:
            del self._windows[k]

    async def set_revoked(self, key: str, ttl_seconds: int) -> None:
        ttl = max(1, int(ttl_seconds))
        async with self._lock:
            now = time.monotonic()
            self._purge_expired_locked(now)
            self._revoked[key] = now + ttl

    async def is_revoked(self, key: str) -> bool:
        async with self._lock:
            now = time.monotonic()
            exp = self._revoked.get(key)
            if exp is None:
                return False
            if exp <= now:
                del self._revoked[key]
                return False
            return True

    async def increment_window(self, key: str, window_seconds: int) -> Tuple[int, int]:
        win = max(1, int(window_seconds))
        async with self._lock:
            now = time.monotonic()
            entry = self._windows.get(key)
            if entry is None or entry[1] <= now:
                reset_at = now + win
                self._windows[key] = (1, reset_at)
                return 1, win
            count = entry[0] + 1
            self._windows[key] = (count, entry[1])
            retry_after = max(1, int(entry[1] - now) + 1)
            return count, retry_after

    async def cleanup_expired(self) -> Tuple[int, int]:
        """Remove expired revocation and rate-limit records."""
        async with self._lock:
            now = time.monotonic()
            before_rev = len(self._revoked)
            before_win = len(self._windows)
            self._purge_expired_locked(now)
            return before_rev - len(self._revoked), before_win - len(self._windows)


class RedisSecurityStore(SecurityStorageBackend):
    """Minimal async RESP2 TCP Redis client supporting AUTH, TLS, timeouts, and TTL keys."""

    backend_name = "redis"
    _MAX_BULK_BYTES = 1024 * 1024

    def __init__(self, redis_url: str, timeout_seconds: float = 1.5) -> None:
        self.redis_url = redis_url
        self.timeout_seconds = max(0.2, float(timeout_seconds))
        parsed = urlsplit(redis_url)
        self.scheme = (parsed.scheme or "redis").lower()
        self.host = parsed.hostname or "localhost"
        self.port = parsed.port or 6379
        self.password = unquote(parsed.password) if parsed.password else None
        self.username = unquote(parsed.username) if parsed.username else None
        self.db = int(parsed.path.lstrip("/") or "0") if parsed.path else 0

    def __repr__(self) -> str:
        return (
            f"RedisSecurityStore(scheme={self.scheme!r}, host={self.host!r}, "
            f"port={self.port}, db={self.db}, timeout={self.timeout_seconds})"
        )

    @staticmethod
    def _encode_cmd(*args: str) -> bytes:
        parts = [f"*{len(args)}\r\n".encode("ascii")]
        for arg in args:
            raw = arg.encode("utf-8")
            parts.append(f"${len(raw)}\r\n".encode("ascii") + raw + b"\r\n")
        return b"".join(parts)

    async def _read_reply(self, reader: asyncio.StreamReader) -> object:
        line = await reader.readline()
        if not line:
            raise SecurityStorageError("Redis connection closed unexpectedly")
        if not line.endswith(b"\r\n"):
            raise SecurityStorageError("Malformed Redis RESP line terminator")
        prefix = line[:1]
        body = line[1:-2].decode("utf-8", errors="replace")
        if prefix == b"+":
            return body
        if prefix == b"-":
            raise SecurityStorageError(f"Redis error reply: {body}")
        if prefix == b":":
            try:
                return int(body)
            except ValueError as exc:
                raise SecurityStorageError("Malformed Redis integer reply") from exc
        if prefix == b"$":
            try:
                length = int(body)
            except ValueError as exc:
                raise SecurityStorageError("Malformed Redis bulk length") from exc
            if length == -1:
                return None
            if length < -1 or length > self._MAX_BULK_BYTES:
                raise SecurityStorageError("Invalid Redis bulk string size")
            data = await reader.readexactly(length + 2)
            if not data.endswith(b"\r\n"):
                raise SecurityStorageError("Malformed Redis bulk string terminator")
            return data[:-2].decode("utf-8", errors="replace")
        if prefix == b"*":
            try:
                count = int(body)
            except ValueError as exc:
                raise SecurityStorageError("Malformed Redis array length") from exc
            if count == -1:
                return None
            if count < -1 or count > 1024:
                raise SecurityStorageError("Invalid Redis array size")
            return [await self._read_reply(reader) for _ in range(count)]
        raise SecurityStorageError(f"Unexpected Redis RESP prefix: {prefix!r}")

    async def _execute_pipeline(self, commands: list[tuple[str, ...]]) -> list[object]:
        ssl_ctx = ssl.create_default_context() if self.scheme == "rediss" else None
        try:
            reader, writer = await asyncio.wait_for(
                asyncio.open_connection(self.host, self.port, ssl=ssl_ctx),
                timeout=self.timeout_seconds,
            )
        except Exception as exc:
            raise SecurityStorageError(f"Redis connection failed ({type(exc).__name__})") from exc

        async def _exchange() -> list[object]:
            auth_cmds: list[tuple[str, ...]] = []
            if self.password:
                if self.username:
                    auth_cmds.append(("AUTH", self.username, self.password))
                else:
                    auth_cmds.append(("AUTH", self.password))
            if self.db:
                auth_cmds.append(("SELECT", str(self.db)))

            all_cmds = auth_cmds + commands
            payload = b"".join(self._encode_cmd(*c) for c in all_cmds)
            writer.write(payload)
            await writer.drain()

            replies = [await self._read_reply(reader) for _ in all_cmds]
            return replies[len(auth_cmds) :]

        try:
            return await asyncio.wait_for(_exchange(), timeout=self.timeout_seconds)
        except SecurityStorageError:
            raise
        except Exception as exc:
            raise SecurityStorageError(f"Redis command failed ({type(exc).__name__})") from exc
        finally:
            writer.close()
            try:
                await asyncio.wait_for(writer.wait_closed(), timeout=0.5)
            except Exception:
                pass

    async def ping(self) -> bool:
        replies = await self._execute_pipeline([("PING",)])
        return replies[0] == "PONG"

    async def set_revoked(self, key: str, ttl_seconds: int) -> None:
        ttl = max(1, int(ttl_seconds))
        replies = await self._execute_pipeline([("SET", key, "1", "EX", str(ttl))])
        if replies[0] != "OK":
            raise SecurityStorageError("Unexpected Redis SET reply during token revocation")

    async def is_revoked(self, key: str) -> bool:
        replies = await self._execute_pipeline([("EXISTS", key)])
        raw = replies[0]
        if isinstance(raw, bool) or not isinstance(raw, int):
            try:
                val = int(raw)  # type: ignore[arg-type]
            except (TypeError, ValueError) as exc:
                raise SecurityStorageError("Unexpected Redis EXISTS reply") from exc
        else:
            val = raw
        return val > 0

    async def increment_window(self, key: str, window_seconds: int) -> Tuple[int, int]:
        win = max(1, int(window_seconds))
        # Atomic INCR + self-healing EXPIRE inside single-threaded Lua execution
        lua = (
            "local c = redis.call('INCR', KEYS[1]) "
            "if c == 1 or redis.call('TTL', KEYS[1]) < 0 then "
            "redis.call('EXPIRE', KEYS[1], tonumber(ARGV[1])) end "
            "local t = redis.call('TTL', KEYS[1]) "
            "return {c, t}"
        )
        replies = await self._execute_pipeline([("EVAL", lua, "1", key, str(win))])
        result = replies[0]
        if not isinstance(result, list) or len(result) < 2:
            raise SecurityStorageError("Unexpected Redis Lua rate-limit response")
        try:
            count = int(result[0])
            raw_ttl = int(result[1])
        except (TypeError, ValueError) as exc:
            raise SecurityStorageError("Malformed Redis Lua integer values") from exc
        ttl = raw_ttl if raw_ttl > 0 else win
        return count, ttl


class PostgresSecurityStore(SecurityStorageBackend):
    """Shared PostgreSQL security store using the existing AsyncConnectionPool."""

    backend_name = "postgres"
    _CLEANUP_INTERVAL_OPS = 50

    def __init__(self, settings: Optional[Settings] = None, timeout_seconds: float = 3.0) -> None:
        self._settings = settings
        self.timeout_seconds = max(0.2, float(timeout_seconds))
        self._initialized_pool_ref: Optional[weakref.ref] = None
        self._schema_lock: Optional[asyncio.Lock] = None
        self._schema_lock_loop: Optional[asyncio.AbstractEventLoop] = None
        self._op_counter = 0

    def _get_schema_lock(self) -> asyncio.Lock:
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            loop = None
        if self._schema_lock is None or (loop is not None and self._schema_lock_loop is not loop):
            self._schema_lock = asyncio.Lock()
            self._schema_lock_loop = loop
        return self._schema_lock

    async def _get_pool(self):
        pool = get_connection_pool()
        if pool is None:
            raise SecurityStorageError("PostgreSQL connection pool is not initialized")
        return pool

    async def _run_with_timeout(self, coro):
        return await asyncio.wait_for(coro, timeout=self.timeout_seconds)

    async def _ensure_tables(self, pool) -> None:
        current = self._initialized_pool_ref() if self._initialized_pool_ref is not None else None
        if current is pool:
            return
        async with self._get_schema_lock():
            current = (
                self._initialized_pool_ref() if self._initialized_pool_ref is not None else None
            )
            if current is pool:
                return
            try:

                async def _init_ddl() -> None:
                    async with pool.connection(timeout=self.timeout_seconds) as conn:
                        await conn.execute(
                            """
                            CREATE TABLE IF NOT EXISTS revoked_tokens (
                                token_key TEXT PRIMARY KEY,
                                expires_at TIMESTAMPTZ NOT NULL
                            )
                            """
                        )
                        await conn.execute(
                            """
                            CREATE INDEX IF NOT EXISTS idx_revoked_tokens_expires_at
                            ON revoked_tokens (expires_at)
                            """
                        )
                        await conn.execute(
                            """
                            CREATE TABLE IF NOT EXISTS rate_limit_counters (
                                bucket_key TEXT PRIMARY KEY,
                                hit_count INTEGER NOT NULL,
                                reset_at TIMESTAMPTZ NOT NULL
                            )
                            """
                        )
                        await conn.execute(
                            """
                            CREATE INDEX IF NOT EXISTS idx_rate_limit_counters_reset_at
                            ON rate_limit_counters (reset_at)
                            """
                        )

                await self._run_with_timeout(_init_ddl())
                try:
                    self._initialized_pool_ref = weakref.ref(pool)
                except TypeError:
                    self._initialized_pool_ref = lambda p=pool: p  # type: ignore[assignment]
            except Exception as exc:
                raise SecurityStorageError(
                    f"PostgreSQL security schema init failed ({type(exc).__name__})"
                ) from exc

    async def ping(self) -> bool:
        pool = await self._get_pool()
        try:

            async def _ping_op() -> bool:
                async with pool.connection(timeout=self.timeout_seconds) as conn:
                    cur = await conn.execute("SELECT 1")
                    row = await cur.fetchone()
                    return row is not None

            return await self._run_with_timeout(_ping_op())
        except Exception as exc:
            raise SecurityStorageError(f"PostgreSQL ping failed ({type(exc).__name__})") from exc

    async def cleanup_expired(self) -> Tuple[int, int]:
        """Delete bounded batches of expired revocation and rate-limit records."""
        pool = await self._get_pool()
        await self._ensure_tables(pool)
        try:

            async def _cleanup_op() -> Tuple[int, int]:
                async with pool.connection(timeout=self.timeout_seconds) as conn:
                    cur_rev = await conn.execute(
                        """
                        DELETE FROM revoked_tokens
                        WHERE ctid IN (
                            SELECT ctid FROM revoked_tokens
                            WHERE expires_at <= NOW()
                            LIMIT 500
                        )
                        """
                    )
                    cur_rl = await conn.execute(
                        """
                        DELETE FROM rate_limit_counters
                        WHERE ctid IN (
                            SELECT ctid FROM rate_limit_counters
                            WHERE reset_at <= NOW()
                            LIMIT 500
                        )
                        """
                    )
                    rev_count = int(getattr(cur_rev, "rowcount", 0) or 0)
                    rl_count = int(getattr(cur_rl, "rowcount", 0) or 0)
                    return rev_count, rl_count

            return await self._run_with_timeout(_cleanup_op())
        except Exception as exc:
            raise SecurityStorageError(
                f"PostgreSQL cleanup_expired failed ({type(exc).__name__})"
            ) from exc

    async def _maybe_periodic_cleanup(self, conn) -> None:
        self._op_counter += 1
        if self._op_counter % self._CLEANUP_INTERVAL_OPS != 0:
            return
        await conn.execute(
            """
            DELETE FROM revoked_tokens
            WHERE ctid IN (
                SELECT ctid FROM revoked_tokens WHERE expires_at <= NOW() LIMIT 200
            )
            """
        )
        await conn.execute(
            """
            DELETE FROM rate_limit_counters
            WHERE ctid IN (
                SELECT ctid FROM rate_limit_counters WHERE reset_at <= NOW() LIMIT 200
            )
            """
        )

    async def set_revoked(self, key: str, ttl_seconds: int) -> None:
        ttl = max(1, int(ttl_seconds))
        pool = await self._get_pool()
        await self._ensure_tables(pool)
        try:

            async def _set_op() -> None:
                async with pool.connection(timeout=self.timeout_seconds) as conn:
                    await conn.execute(
                        """
                        INSERT INTO revoked_tokens (token_key, expires_at)
                        VALUES (%s, NOW() + make_interval(secs => %s))
                        ON CONFLICT (token_key) DO UPDATE SET expires_at = EXCLUDED.expires_at
                        """,
                        (key, ttl),
                    )

            await self._run_with_timeout(_set_op())
        except Exception as exc:
            raise SecurityStorageError(
                f"PostgreSQL set_revoked failed ({type(exc).__name__})"
            ) from exc

    async def is_revoked(self, key: str) -> bool:
        pool = await self._get_pool()
        await self._ensure_tables(pool)
        try:

            async def _check_op() -> bool:
                async with pool.connection(timeout=self.timeout_seconds) as conn:
                    cur = await conn.execute(
                        """
                        SELECT 1 FROM revoked_tokens
                        WHERE token_key = %s AND expires_at > NOW()
                        LIMIT 1
                        """,
                        (key,),
                    )
                    row = await cur.fetchone()
                    await self._maybe_periodic_cleanup(conn)
                    return row is not None

            return await self._run_with_timeout(_check_op())
        except Exception as exc:
            raise SecurityStorageError(
                f"PostgreSQL is_revoked failed ({type(exc).__name__})"
            ) from exc

    async def increment_window(self, key: str, window_seconds: int) -> Tuple[int, int]:
        win = max(1, int(window_seconds))
        pool = await self._get_pool()
        await self._ensure_tables(pool)
        try:

            async def _inc_op() -> Tuple[int, int]:
                async with pool.connection(timeout=self.timeout_seconds) as conn:
                    cur = await conn.execute(
                        """
                        INSERT INTO rate_limit_counters (bucket_key, hit_count, reset_at)
                        VALUES (%s, 1, NOW() + make_interval(secs => %s))
                        ON CONFLICT (bucket_key) DO UPDATE SET
                            hit_count = CASE
                                WHEN rate_limit_counters.reset_at <= NOW() THEN 1
                                ELSE rate_limit_counters.hit_count + 1
                            END,
                            reset_at = CASE
                                WHEN rate_limit_counters.reset_at <= NOW()
                                THEN NOW() + make_interval(secs => %s)
                                ELSE rate_limit_counters.reset_at
                            END
                        RETURNING hit_count,
                            GREATEST(1, CEIL(EXTRACT(EPOCH FROM (reset_at - NOW())))::int)
                        """,
                        (key, win, win),
                    )
                    row = await cur.fetchone()
                    await self._maybe_periodic_cleanup(conn)
                    if not row:
                        return 1, win
                    return int(row[0]), int(row[1])

            return await self._run_with_timeout(_inc_op())
        except Exception as exc:
            raise SecurityStorageError(
                f"PostgreSQL increment_window failed ({type(exc).__name__})"
            ) from exc


_storage_instance: Optional[SecurityStorageBackend] = None
_storage_key: Optional[tuple] = None


def get_security_storage(settings: Optional[Settings] = None) -> SecurityStorageBackend:
    """Resolve the active SecurityStorageBackend from settings."""
    global _storage_instance, _storage_key
    cfg = settings or get_settings()
    mode = cfg.security_storage_backend.strip().lower()
    env = cfg.app_env.strip().lower()
    key = (mode, env, cfg.redis_url, cfg.security_redis_timeout_seconds, cfg.checkpoint_backend)
    if _storage_instance is not None and _storage_key == key:
        return _storage_instance

    if mode == "redis":
        _storage_instance = RedisSecurityStore(
            redis_url=cfg.redis_url,
            timeout_seconds=cfg.security_redis_timeout_seconds,
        )
    elif mode == "postgres":
        _storage_instance = PostgresSecurityStore(settings=cfg)
    elif mode == "memory":
        if env == "production":
            raise RuntimeError(
                "Process-local 'memory' security storage is prohibited in production."
            )
        _storage_instance = InMemorySecurityStore()
    else:
        # "auto": in production prefer Redis (when configured) or Postgres; never memory.
        if env == "production":
            if cfg.redis_url:
                _storage_instance = RedisSecurityStore(
                    redis_url=cfg.redis_url,
                    timeout_seconds=cfg.security_redis_timeout_seconds,
                )
            else:
                _storage_instance = PostgresSecurityStore(settings=cfg)
        else:
            _storage_instance = InMemorySecurityStore()

    _storage_key = key
    return _storage_instance


def reset_security_storage() -> None:
    """Reset cached security storage instance (for tests and lifespan shutdown)."""
    global _storage_instance, _storage_key
    _storage_instance = None
    _storage_key = None
