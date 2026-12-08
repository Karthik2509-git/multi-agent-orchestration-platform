"""Configurable API rate limiting with trusted proxy IP extraction and 429 headers."""

from __future__ import annotations

import hashlib
import ipaddress
import time
from contextvars import ContextVar, Token
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Tuple

from fastapi import Request

from src.app.core.config import Settings, get_settings
from src.app.core.logging import get_logger
from src.app.observability.metrics import record_rate_limit_decision, record_security_storage_error
from src.app.security.storage import (
    SecurityStorageBackend,
    SecurityStorageError,
    get_security_storage,
)

logger = get_logger(__name__)


@dataclass(frozen=True)
class RateLimitDecision:
    """Outcome of a single rate-limit evaluation."""

    allowed: bool
    tier: str
    limit: int
    remaining: int
    retry_after_seconds: int
    reset_epoch: int
    storage_error: bool = False


def _parse_networks(cidrs: List[str]) -> List[ipaddress._BaseNetwork]:
    nets: List[ipaddress._BaseNetwork] = []
    for entry in cidrs:
        clean = entry.strip()
        if not clean:
            continue
        try:
            nets.append(ipaddress.ip_network(clean, strict=False))
        except ValueError:
            logger.warning("Ignoring invalid trusted proxy CIDR: '%s'", clean)
    return nets


def _is_trusted_proxy(ip_str: str, networks: List[ipaddress._BaseNetwork]) -> bool:
    if not networks:
        return False
    try:
        ip_obj = ipaddress.ip_address(ip_str.strip())
    except ValueError:
        return False
    if isinstance(ip_obj, ipaddress.IPv6Address) and ip_obj.ipv4_mapped is not None:
        ip_obj = ip_obj.ipv4_mapped
    return any(ip_obj in net for net in networks)


def _normalize_ip(ip_str: str) -> str:
    ip_obj = ipaddress.ip_address(ip_str.strip())
    if isinstance(ip_obj, ipaddress.IPv6Address) and ip_obj.ipv4_mapped is not None:
        return str(ip_obj.ipv4_mapped)
    return str(ip_obj)


def extract_client_ip(request: Request, trusted_proxy_cidrs: List[str]) -> str:
    """Extract client IP safely without trusting arbitrary X-Forwarded-For headers."""
    peer_raw = request.client.host if request.client and request.client.host else "unknown"
    try:
        peer_ip = _normalize_ip(peer_raw)
    except ValueError:
        peer_ip = peer_raw

    networks = _parse_networks(trusted_proxy_cidrs)
    if not networks or not _is_trusted_proxy(peer_ip, networks):
        return peer_ip

    xff = request.headers.get("X-Forwarded-For", "")
    if not xff:
        return peer_ip

    # Walk right-to-left skipping trusted proxy hops so client spoofing on the left is ignored
    hops = [h.strip() for h in xff.split(",") if h.strip()]
    for hop in reversed(hops):
        try:
            normalized_hop = _normalize_ip(hop)
        except ValueError:
            return peer_ip
        if not _is_trusted_proxy(normalized_hop, networks):
            return normalized_hop
    return peer_ip


def _classify_endpoint_tier(
    path: str, settings: Settings, method: str = "GET"
) -> Tuple[str, int, int]:
    """Return (tier_name, limit_requests, window_seconds) for the request path and method."""
    window = max(1, settings.rate_limit_window_seconds)
    normalized_path = path.rstrip("/") or "/"
    normalized_method = method.upper().strip()
    if normalized_path.startswith("/api/v1/orchestration") or normalized_path.startswith(
        "/api/v1/agent"
    ):
        return "orchestration", settings.rate_limit_orchestration_requests, window
    if normalized_path.startswith("/api/v1/knowledge/documents") and normalized_method in {
        "POST",
        "PUT",
        "PATCH",
    }:
        return "upload", settings.rate_limit_upload_requests, window
    if normalized_path.startswith("/api/v1/auth"):
        return "auth", settings.rate_limit_auth_requests, window
    return "global", settings.rate_limit_default_requests, window


def _hash_subject(raw: str) -> str:
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:24]


class RateLimiterService:
    """Distributed fixed-window + burst rate limiter backed by SecurityStorageBackend."""

    def __init__(self, storage: SecurityStorageBackend, settings: Settings) -> None:
        self.storage = storage
        self.settings = settings

    async def check_request(
        self,
        request: Request,
        *,
        user_id: Optional[str] = None,
        is_admin: bool = False,
        ip_shield: bool = False,
    ) -> RateLimitDecision:
        """Evaluate global/endpoint rate limit for IP, pre-auth IP shield, or authenticated user."""
        if not self.settings.rate_limit_enabled:
            return RateLimitDecision(
                allowed=True,
                tier="global",
                limit=0,
                remaining=0,
                retry_after_seconds=0,
                reset_epoch=int(time.time()),
            )

        tier, base_limit, window = _classify_endpoint_tier(
            request.url.path,
            self.settings,
            method=request.method,
        )
        effective_limit = base_limit
        if ip_shield:
            effective_limit = int(base_limit * max(1.0, self.settings.rate_limit_admin_multiplier))
        elif user_id and is_admin and self.settings.rate_limit_admin_multiplier > 1.0:
            effective_limit = int(base_limit * self.settings.rate_limit_admin_multiplier)
        effective_limit = max(1, effective_limit)

        if user_id:
            subject_key = f"user:{_hash_subject(user_id)}"
        else:
            client_ip = extract_client_ip(request, self.settings.trusted_proxy_cidrs)
            prefix = "ip_shield" if ip_shield else "ip"
            subject_key = f"{prefix}:{_hash_subject(client_ip)}"

        bucket_key = f"rl:{tier}:{subject_key}"
        try:
            count, retry_after = await self.storage.increment_window(bucket_key, window)
            reset_epoch = int(time.time()) + retry_after
            if count > effective_limit:
                record_rate_limit_decision(tier=tier, outcome="rejected")
                return RateLimitDecision(
                    allowed=False,
                    tier=tier,
                    limit=effective_limit,
                    remaining=0,
                    retry_after_seconds=retry_after,
                    reset_epoch=reset_epoch,
                )
            record_rate_limit_decision(tier=tier, outcome="allowed")
            return RateLimitDecision(
                allowed=True,
                tier=tier,
                limit=effective_limit,
                remaining=max(0, effective_limit - count),
                retry_after_seconds=0,
                reset_epoch=reset_epoch,
            )
        except SecurityStorageError as exc:
            logger.warning(
                "Rate-limit storage error (%s) on tier '%s': %s",
                self.storage.backend_name,
                tier,
                exc,
            )
            record_security_storage_error(
                backend=self.storage.backend_name,
                operation="rate_limit",
            )
            record_rate_limit_decision(tier=tier, outcome="error")
            if self.settings.rate_limit_fail_closed:
                return RateLimitDecision(
                    allowed=False,
                    tier=tier,
                    limit=effective_limit,
                    remaining=0,
                    retry_after_seconds=5,
                    reset_epoch=int(time.time()) + 5,
                    storage_error=True,
                )
            return RateLimitDecision(
                allowed=True,
                tier=tier,
                limit=effective_limit,
                remaining=1,
                retry_after_seconds=0,
                reset_epoch=int(time.time()) + window,
                storage_error=True,
            )


_rate_limiter_instance: Optional[RateLimiterService] = None
_rate_limiter_key: Optional[tuple] = None


def get_rate_limiter(settings: Optional[Settings] = None) -> RateLimiterService:
    """Return configured RateLimiterService bound to active SecurityStorageBackend."""
    global _rate_limiter_instance, _rate_limiter_key
    cfg = settings or get_settings()
    storage = get_security_storage(cfg)
    key = (
        id(storage),
        cfg.rate_limit_enabled,
        cfg.rate_limit_window_seconds,
        cfg.rate_limit_default_requests,
        cfg.rate_limit_orchestration_requests,
        cfg.rate_limit_upload_requests,
        cfg.rate_limit_auth_requests,
        cfg.rate_limit_admin_multiplier,
        cfg.rate_limit_fail_closed,
        tuple(cfg.trusted_proxy_cidrs),
    )
    if _rate_limiter_instance is None or _rate_limiter_key != key:
        _rate_limiter_instance = RateLimiterService(storage=storage, settings=cfg)
        _rate_limiter_key = key
    return _rate_limiter_instance


def reset_rate_limiter() -> None:
    """Clear cached RateLimiterService (for tests)."""
    global _rate_limiter_instance, _rate_limiter_key
    _rate_limiter_instance = None
    _rate_limiter_key = None


_rate_limit_request_ctx: ContextVar[Optional[Dict[str, Any]]] = ContextVar(
    "rate_limit_request_ctx", default=None
)


def init_rate_limit_context(
    decision: RateLimitDecision, *, ip_bucket_charged: bool
) -> Tuple[Dict[str, Any], Token]:
    """Bind mutable per-request rate-limit state across Starlette BaseHTTPMiddleware tasks."""
    ctx: Dict[str, Any] = {
        "decision": decision,
        "ip_bucket_charged": ip_bucket_charged,
    }
    tok = _rate_limit_request_ctx.set(ctx)
    return ctx, tok


def get_rate_limit_context() -> Optional[Dict[str, Any]]:
    """Return mutable per-request rate-limit state if initialized by middleware."""
    return _rate_limit_request_ctx.get()


def reset_rate_limit_context(token: Optional[Token]) -> None:
    """Restore previous rate-limit context on middleware exit."""
    if token is not None:
        _rate_limit_request_ctx.reset(token)
