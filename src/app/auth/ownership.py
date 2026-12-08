"""Backend resource ownership registry and tenant isolation enforcement."""

from dataclasses import dataclass
from typing import Any, Dict, Optional, Tuple

from fastapi import HTTPException, status

from src.app.auth.models import AuthenticatedUser
from src.app.core.config import Settings, get_settings
from src.app.core.logging import get_logger
from src.app.memory.working_memory import get_connection_pool

logger = get_logger(__name__)


@dataclass(frozen=True)
class OwnershipRecord:
    """Ownership binding for a persisted platform resource."""

    resource_type: str
    resource_id: str
    owner_id: str
    tenant_id: str


class OwnershipService:
    """Tracks and enforces backend ownership across threads, documents, and memories."""

    def __init__(self) -> None:
        self._memory_records: Dict[Tuple[str, str], OwnershipRecord] = {}
        self._table_initialized_pool_id: Optional[int] = None

    async def _ensure_pg_table(self, pool: Any) -> None:
        pool_id = id(pool)
        if self._table_initialized_pool_id == pool_id:
            return
        async with pool.connection(timeout=3.0) as conn:
            await conn.execute(
                """
                CREATE TABLE IF NOT EXISTS resource_ownership (
                    resource_type TEXT NOT NULL,
                    resource_id TEXT NOT NULL,
                    owner_id TEXT NOT NULL,
                    tenant_id TEXT NOT NULL,
                    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                    PRIMARY KEY (resource_type, resource_id)
                );
                """
            )
        self._table_initialized_pool_id = pool_id

    async def register_owner(
        self,
        resource_type: str,
        resource_id: str,
        owner_id: str,
        tenant_id: str,
        settings: Optional[Settings] = None,
    ) -> OwnershipRecord:
        """Persist ownership record for a resource (PostgreSQL when active, else in-memory)."""
        record = OwnershipRecord(
            resource_type=resource_type,
            resource_id=resource_id,
            owner_id=owner_id,
            tenant_id=tenant_id,
        )
        cfg = settings or get_settings()
        pool = get_connection_pool() if cfg.checkpoint_backend == "postgres" else None
        if pool is not None:
            try:
                await self._ensure_pg_table(pool)
                async with pool.connection(timeout=3.0) as conn:
                    await conn.execute(
                        """
                        INSERT INTO resource_ownership (
                            resource_type, resource_id, owner_id, tenant_id
                        )
                        VALUES (%s, %s, %s, %s)
                        ON CONFLICT (resource_type, resource_id) DO NOTHING;
                        """,
                        (resource_type, resource_id, owner_id, tenant_id),
                    )
            except Exception as exc:
                logger.warning("Failed persisting ownership to PostgreSQL: %s", exc)
        self._memory_records.setdefault((resource_type, resource_id), record)
        return record

    async def get_owner(
        self,
        resource_type: str,
        resource_id: str,
        settings: Optional[Settings] = None,
    ) -> Optional[OwnershipRecord]:
        """Lookup ownership record for a resource."""
        cfg = settings or get_settings()
        pool = get_connection_pool() if cfg.checkpoint_backend == "postgres" else None
        if pool is not None:
            try:
                await self._ensure_pg_table(pool)
                async with pool.connection(timeout=3.0) as conn:
                    cur = await conn.execute(
                        """
                        SELECT owner_id, tenant_id
                        FROM resource_ownership
                        WHERE resource_type = %s AND resource_id = %s;
                        """,
                        (resource_type, resource_id),
                    )
                    row = await cur.fetchone()
                    if row:
                        return OwnershipRecord(
                            resource_type=resource_type,
                            resource_id=resource_id,
                            owner_id=str(row[0]),
                            tenant_id=str(row[1]),
                        )
            except Exception as exc:
                logger.warning("Failed querying ownership from PostgreSQL: %s", exc)
        return self._memory_records.get((resource_type, resource_id))

    async def delete_owner(
        self,
        resource_type: str,
        resource_id: str,
        settings: Optional[Settings] = None,
    ) -> None:
        """Delete an ownership record when the underlying resource is deleted."""
        self._memory_records.pop((resource_type, resource_id), None)
        cfg = settings or get_settings()
        pool = get_connection_pool() if cfg.checkpoint_backend == "postgres" else None
        if pool is not None:
            try:
                await self._ensure_pg_table(pool)
                async with pool.connection(timeout=3.0) as conn:
                    await conn.execute(
                        """
                        DELETE FROM resource_ownership
                        WHERE resource_type = %s AND resource_id = %s;
                        """,
                        (resource_type, resource_id),
                    )
            except Exception as exc:
                logger.warning("Failed deleting ownership from PostgreSQL: %s", exc)

    def reset(self) -> None:
        """Clear in-memory ownership records (for test isolation)."""
        self._memory_records.clear()
        self._table_initialized_pool_id = None


_ownership_service = OwnershipService()


def get_ownership_service() -> OwnershipService:
    """Return global OwnershipService singleton."""
    return _ownership_service


def reset_ownership_service() -> None:
    """Reset global OwnershipService singleton (primarily for testing)."""
    _ownership_service.reset()


def verify_resource_access(
    user: AuthenticatedUser,
    owner_id: Optional[str],
    tenant_id: Optional[str],
    resource_label: str = "resource",
) -> None:
    """Enforce ownership and tenant isolation; admins may access within their tenant."""
    if tenant_id and user.tenant_id != tenant_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Forbidden: {resource_label} belongs to a different tenant.",
        )
    if user.is_admin:
        return
    if owner_id is None or owner_id != user.user_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Forbidden: you do not own this {resource_label}.",
        )
