"""JWT / OIDC access-token revocation service backed by SecurityStorageBackend."""

from __future__ import annotations

import hashlib
import time
from typing import Optional

from src.app.core.config import Settings, get_settings
from src.app.core.logging import get_logger
from src.app.observability.metrics import (
    record_revocation_check,
    record_security_storage_error,
)
from src.app.security.storage import (
    SecurityStorageBackend,
    SecurityStorageError,
    get_security_storage,
)

logger = get_logger(__name__)


def build_revocation_key(
    *, jti: Optional[str], issuer: Optional[str], raw_token: Optional[str]
) -> str:
    """Derive a collision-resistant SHA-256 revocation key without ever storing raw tokens."""
    if jti and jti.strip():
        material = f"jti:{issuer or ''}:{jti.strip()}"
    elif raw_token:
        material = f"tok:{raw_token}"
    else:
        raise ValueError("Either 'jti' or 'raw_token' is required to compute revocation key.")
    digest = hashlib.sha256(material.encode("utf-8")).hexdigest()
    return f"revoked:{digest}"


class TokenRevocationService:
    """Coordinates token revocation writes and lookups with fail-closed support."""

    def __init__(self, storage: SecurityStorageBackend, settings: Settings) -> None:
        self.storage = storage
        self.settings = settings

    async def revoke_token(
        self,
        *,
        jti: Optional[str] = None,
        issuer: Optional[str] = None,
        raw_token: Optional[str] = None,
        exp: Optional[int] = None,
    ) -> int:
        """Revoke a token until its natural expiration timestamp (`exp`). Returns TTL seconds."""
        now = int(time.time())
        if exp is not None:
            ttl_seconds = max(1, int(exp) - now)
        else:
            ttl_seconds = max(60, self.settings.revocation_default_ttl_seconds)

        key = build_revocation_key(jti=jti, issuer=issuer, raw_token=raw_token)
        try:
            await self.storage.set_revoked(key, ttl_seconds)
        except SecurityStorageError as exc:
            logger.error(
                "Revocation write failed on backend '%s': %s",
                self.storage.backend_name,
                exc,
            )
            record_security_storage_error(
                backend=self.storage.backend_name,
                operation="revocation_write",
            )
            raise
        logger.info(
            "Token revocation recorded (ttl=%ds, backend=%s)",
            ttl_seconds,
            self.storage.backend_name,
        )
        return ttl_seconds

    async def is_token_revoked(
        self,
        *,
        jti: Optional[str],
        issuer: Optional[str],
        raw_token: str,
    ) -> bool:
        """Check whether a verified token has been revoked."""
        if not self.settings.revocation_enabled:
            record_revocation_check(outcome="skipped")
            return False

        key = build_revocation_key(jti=jti, issuer=issuer, raw_token=raw_token)
        try:
            revoked = await self.storage.is_revoked(key)
            record_revocation_check(outcome="revoked" if revoked else "allowed")
            return revoked
        except SecurityStorageError as exc:
            logger.error(
                "Revocation check failed on backend '%s': %s",
                self.storage.backend_name,
                exc,
            )
            record_security_storage_error(
                backend=self.storage.backend_name,
                operation="revocation_check",
            )
            record_revocation_check(outcome="error")
            if self.settings.revocation_fail_closed:
                raise
            return False


_revocation_instance: Optional[TokenRevocationService] = None
_revocation_key: Optional[tuple] = None


def get_revocation_service(settings: Optional[Settings] = None) -> TokenRevocationService:
    """Return configured TokenRevocationService bound to active SecurityStorageBackend."""
    global _revocation_instance, _revocation_key
    cfg = settings or get_settings()
    storage = get_security_storage(cfg)
    key = (
        id(storage),
        cfg.revocation_enabled,
        cfg.revocation_fail_closed,
        cfg.revocation_default_ttl_seconds,
    )
    if _revocation_instance is None or _revocation_key != key:
        _revocation_instance = TokenRevocationService(storage=storage, settings=cfg)
        _revocation_key = key
    return _revocation_instance


def reset_revocation_service() -> None:
    """Clear cached TokenRevocationService (for tests)."""
    global _revocation_instance, _revocation_key
    _revocation_instance = None
    _revocation_key = None
