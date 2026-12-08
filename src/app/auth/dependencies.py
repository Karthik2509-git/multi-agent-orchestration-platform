"""Reusable FastAPI authentication and RBAC authorization dependencies."""

from typing import Callable, Optional

from fastapi import Depends, HTTPException, Request, status

from src.app.auth.models import (
    AuthenticatedUser,
    Permission,
    Role,
    resolve_permissions,
)
from src.app.auth.providers import AuthenticationError, OIDCJWTValidator
from src.app.core.config import Settings, get_settings
from src.app.core.logging import get_logger

logger = get_logger(__name__)

_validator_cache: dict[tuple, OIDCJWTValidator] = {}


def _get_token_validator(settings: Settings) -> OIDCJWTValidator:
    cache_key = (
        settings.auth_mode,
        settings.jwt_secret_key,
        settings.jwt_public_key,
        tuple(settings.jwt_algorithms),
        settings.jwt_issuer,
        settings.jwt_audience,
        settings.jwt_require_jti,
        settings.revocation_enabled,
        settings.revocation_fail_closed,
        settings.revocation_default_ttl_seconds,
        settings.security_storage_backend,
        settings.security_redis_timeout_seconds,
        settings.oidc_issuer,
        settings.oidc_audience,
        settings.oidc_jwks_url,
        settings.auth_jwks_cache_ttl_seconds,
    )
    validator = _validator_cache.get(cache_key)
    if validator is None:
        validator = OIDCJWTValidator(settings)
        _validator_cache[cache_key] = validator
    return validator


def clear_auth_caches() -> None:
    """Reset cached validators and security stores (primarily for tests)."""
    from src.app.auth.revocation import reset_revocation_service
    from src.app.security import reset_rate_limiter, reset_security_storage

    _validator_cache.clear()
    reset_revocation_service()
    reset_rate_limiter()
    reset_security_storage()


def _extract_token_from_request(request: Request, cookie_name: str) -> Optional[str]:
    """Extract bearer token from Authorization header or secure HTTPOnly BFF cookie."""
    auth_header = request.headers.get("Authorization", "")
    if auth_header:
        parts = auth_header.split(" ", 1)
        if len(parts) == 2 and parts[0].lower() == "bearer" and parts[1].strip():
            return parts[1].strip()
        raise AuthenticationError("Malformed Authorization header.")

    cookie_token = request.cookies.get(cookie_name)
    if cookie_token and cookie_token.strip():
        return cookie_token.strip()

    return None


def _build_dev_user(settings: Settings) -> AuthenticatedUser:
    """Construct explicit local-development user when dev bypass is explicitly enabled."""
    if settings.app_env.strip().lower() == "production":
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Development authentication is strictly prohibited in production.",
        )
    role = Role(settings.auth_dev_role.strip().lower())
    roles = frozenset({role})
    return AuthenticatedUser(
        user_id=settings.auth_dev_user_id,
        tenant_id=settings.auth_dev_tenant_id,
        roles=roles,
        permissions=resolve_permissions(roles),
        auth_method="dev",
    )


async def get_current_user(
    request: Request,
    settings: Settings = Depends(get_settings),
) -> AuthenticatedUser:
    """Authenticate the incoming request and return an AuthenticatedUser."""
    mode = settings.auth_mode.strip().lower()

    if mode == "dev":
        if not settings.auth_dev_bypass_enabled or settings.app_env.strip().lower() == "production":
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Authentication required.",
                headers={"WWW-Authenticate": "Bearer"},
            )
        return _build_dev_user(settings)

    from src.app.security.rate_limit import get_rate_limit_context, get_rate_limiter

    limiter = get_rate_limiter(settings)
    rl_ctx = get_rate_limit_context()

    def _raise_rate_limit_exception(decision) -> None:
        if decision.storage_error:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Rate limiting service temporarily unavailable.",
                headers={"Retry-After": str(decision.retry_after_seconds)},
            )
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Rate limit exceeded. Please retry later.",
            headers={
                "Retry-After": str(decision.retry_after_seconds),
                "X-RateLimit-Limit": str(decision.limit),
                "X-RateLimit-Remaining": "0",
                "X-RateLimit-Reset": str(decision.reset_epoch),
            },
        )

    try:
        token = _extract_token_from_request(request, settings.auth_cookie_name)
        if not token:
            raise AuthenticationError("Missing authentication credentials.")
        validator = _get_token_validator(settings)
        user = await validator.validate_token(token)
    except AuthenticationError as exc:
        already_charged = bool(rl_ctx.get("ip_bucket_charged")) if rl_ctx is not None else False
        if not already_charged:
            fail_decision = await limiter.check_request(request)
            if rl_ctx is not None:
                rl_ctx["decision"] = fail_decision
                rl_ctx["ip_bucket_charged"] = True
            if not fail_decision.allowed:
                _raise_rate_limit_exception(fail_decision)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=str(exc),
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc

    decision = await limiter.check_request(
        request,
        user_id=user.user_id,
        is_admin=user.is_admin,
    )
    if not decision.allowed:
        _raise_rate_limit_exception(decision)
    if rl_ctx is not None:
        rl_ctx["decision"] = decision
    return user


def require_permission(permission: Permission) -> Callable[..., AuthenticatedUser]:
    """Dependency factory enforcing that the authenticated user holds `permission`."""

    async def _dependency(
        current_user: AuthenticatedUser = Depends(get_current_user),
    ) -> AuthenticatedUser:
        if not current_user.has_permission(permission):
            logger.warning(
                "Authorization denied: user='%s' missing permission='%s'",
                current_user.user_id,
                permission.value,
            )
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Forbidden: missing required permission '{permission.value}'.",
            )
        return current_user

    return _dependency


def require_role(role: Role) -> Callable[..., AuthenticatedUser]:
    """Dependency factory enforcing that the authenticated user holds `role`."""

    async def _dependency(
        current_user: AuthenticatedUser = Depends(get_current_user),
    ) -> AuthenticatedUser:
        if not current_user.has_role(role):
            logger.warning(
                "Authorization denied: user='%s' missing role='%s'",
                current_user.user_id,
                role.value,
            )
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Forbidden: requires role '{role.value}'.",
            )
        return current_user

    return _dependency
