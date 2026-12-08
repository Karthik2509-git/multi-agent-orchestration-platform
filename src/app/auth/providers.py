"""OIDC and JWT token verification providers using PyJWT and cryptography."""

import time
from abc import ABC, abstractmethod
from typing import Any, Dict, FrozenSet, List, Optional, Set

import httpx
import jwt
from jwt import InvalidTokenError, PyJWK

from src.app.auth.models import AuthenticatedUser, Permission, Role, resolve_permissions
from src.app.core.config import Settings
from src.app.core.logging import get_logger

logger = get_logger(__name__)

ALLOWED_ASYMMETRIC_ALGS: Set[str] = {"RS256", "RS384", "RS512", "ES256", "ES384", "EdDSA"}
ALLOWED_SYMMETRIC_ALGS: Set[str] = {"HS256", "HS384", "HS512"}


class AuthenticationError(Exception):
    """Raised when credentials are missing, malformed, expired, or fail validation."""


class TokenValidator(ABC):
    """Abstract interface for token verification against JWT or OIDC providers."""

    @abstractmethod
    async def validate_token(self, token: str) -> AuthenticatedUser:
        """Cryptographically verify a token and return an AuthenticatedUser."""
        pass


def _extract_roles(claims: Dict[str, Any]) -> FrozenSet[Role]:
    """Extract normalized Role values from standard JWT/OIDC claims."""
    raw_roles: List[str] = []

    direct_roles = claims.get("roles")
    if isinstance(direct_roles, list):
        raw_roles.extend(str(r) for r in direct_roles)
    elif isinstance(direct_roles, str):
        raw_roles.extend(direct_roles.split())

    single_role = claims.get("role")
    if isinstance(single_role, str):
        raw_roles.append(single_role)

    realm_access = claims.get("realm_access")
    if isinstance(realm_access, dict) and isinstance(realm_access.get("roles"), list):
        raw_roles.extend(str(r) for r in realm_access["roles"])

    cognito_groups = claims.get("cognito:groups")
    if isinstance(cognito_groups, list):
        raw_roles.extend(str(g) for g in cognito_groups)

    resolved: Set[Role] = set()
    for raw in raw_roles:
        normalized = raw.strip().lower()
        try:
            resolved.add(Role(normalized))
        except ValueError:
            continue
    return frozenset(resolved)


def _extract_explicit_permissions(claims: Dict[str, Any]) -> FrozenSet[Permission]:
    """Extract valid Permission grants from 'permissions' or 'scope' claims."""
    raw_perms: List[str] = []
    perms_claim = claims.get("permissions")
    if isinstance(perms_claim, list):
        raw_perms.extend(str(p) for p in perms_claim)
    elif isinstance(perms_claim, str):
        raw_perms.extend(perms_claim.split())

    scope_claim = claims.get("scope")
    if isinstance(scope_claim, str):
        raw_perms.extend(scope_claim.split())

    resolved: Set[Permission] = set()
    for raw in raw_perms:
        normalized = raw.strip().lower()
        try:
            resolved.add(Permission(normalized))
        except ValueError:
            continue
    return frozenset(resolved)


class OIDCJWTValidator(TokenValidator):
    """Validates JWT tokens using static keys (JWT mode) or OIDC JWKS discovery (OIDC mode)."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self._jwks_cache: Optional[List[Dict[str, Any]]] = None
        self._jwks_fetched_at: float = 0.0
        self._discovered_jwks_uri: Optional[str] = None

    async def _resolve_jwks_uri(self) -> str:
        if self.settings.oidc_jwks_url:
            return self.settings.oidc_jwks_url
        if self._discovered_jwks_uri:
            return self._discovered_jwks_uri

        issuer = self.settings.oidc_issuer.rstrip("/")
        if not issuer:
            raise AuthenticationError("OIDC issuer is not configured.")

        discovery_url = f"{issuer}/.well-known/openid-configuration"
        try:
            async with httpx.AsyncClient(timeout=5.0) as client:
                resp = await client.get(discovery_url)
                resp.raise_for_status()
                doc = resp.json()
        except Exception as exc:
            logger.warning("OIDC discovery fetch failed: %s", type(exc).__name__)
            raise AuthenticationError("Identity provider discovery failed.") from exc

        jwks_uri = doc.get("jwks_uri")
        if not jwks_uri or not isinstance(jwks_uri, str):
            raise AuthenticationError("OIDC discovery document missing jwks_uri.")
        self._discovered_jwks_uri = jwks_uri
        return jwks_uri

    async def _get_jwks_keys(self, force_refresh: bool = False) -> List[Dict[str, Any]]:
        now = time.monotonic()
        ttl = max(10, self.settings.auth_jwks_cache_ttl_seconds)
        if (
            not force_refresh
            and self._jwks_cache is not None
            and (now - self._jwks_fetched_at) < ttl
        ):
            return self._jwks_cache

        jwks_uri = await self._resolve_jwks_uri()
        try:
            async with httpx.AsyncClient(timeout=5.0) as client:
                resp = await client.get(jwks_uri)
                resp.raise_for_status()
                payload = resp.json()
        except Exception as exc:
            logger.warning("JWKS fetch failed: %s", type(exc).__name__)
            raise AuthenticationError("Unable to retrieve identity provider signing keys.") from exc

        keys = payload.get("keys")
        if not isinstance(keys, list) or not keys:
            raise AuthenticationError("Identity provider returned empty JWKS.")
        self._jwks_cache = keys
        self._jwks_fetched_at = now
        return keys

    async def _get_oidc_signing_key(self, token: str) -> Any:
        try:
            header = jwt.get_unverified_header(token)
        except InvalidTokenError as exc:
            raise AuthenticationError("Malformed JWT header.") from exc

        alg = str(header.get("alg", "")).strip()
        if alg not in ALLOWED_ASYMMETRIC_ALGS:
            raise AuthenticationError("Unsupported JWT signing algorithm.")

        kid = header.get("kid")
        keys = await self._get_jwks_keys(force_refresh=False)
        matched = [k for k in keys if (kid is None or k.get("kid") == kid)]
        if not matched:
            keys = await self._get_jwks_keys(force_refresh=True)
            matched = [k for k in keys if (kid is None or k.get("kid") == kid)]

        if not matched:
            raise AuthenticationError("No matching signing key found for token.")

        try:
            jwk_obj = PyJWK.from_dict(matched[0])
            return jwk_obj.key, [alg]
        except Exception as exc:
            raise AuthenticationError("Invalid signing key in JWKS.") from exc

    async def validate_token(self, token: str) -> AuthenticatedUser:
        """Verify token signature, issuer, audience, and expiry, returning AuthenticatedUser."""
        if not token or not token.strip():
            raise AuthenticationError("Authentication token is required.")

        mode = self.settings.auth_mode.lower().strip()
        decode_options = {
            "verify_signature": True,
            "verify_exp": True,
            "verify_nbf": True,
            "require": ["sub", "exp"],
        }

        if mode == "oidc":
            key, algorithms = await self._get_oidc_signing_key(token)
            issuer = self.settings.oidc_issuer or None
            audience = self.settings.oidc_audience or None
        elif mode == "jwt":
            configured_algs = [
                a.strip() for a in self.settings.jwt_algorithms if a.strip().lower() != "none"
            ]
            if self.settings.jwt_public_key:
                key = self.settings.jwt_public_key
                algorithms = [a for a in configured_algs if a in ALLOWED_ASYMMETRIC_ALGS] or [
                    "RS256"
                ]
            elif self.settings.jwt_secret_key:
                key = self.settings.jwt_secret_key
                algorithms = [a for a in configured_algs if a in ALLOWED_SYMMETRIC_ALGS] or [
                    "HS256"
                ]
            else:
                raise AuthenticationError("JWT verification key is not configured.")
            issuer = self.settings.jwt_issuer or None
            audience = self.settings.jwt_audience or None
        else:
            raise AuthenticationError(f"Token verification unsupported in auth_mode='{mode}'.")

        try:
            claims = jwt.decode(
                token,
                key=key,
                algorithms=algorithms,
                issuer=issuer,
                audience=audience,
                options=decode_options,
            )
        except InvalidTokenError as exc:
            logger.warning("JWT validation rejected: %s", type(exc).__name__)
            raise AuthenticationError("Invalid or expired authentication token.") from exc

        sub = str(claims.get("sub", "")).strip()
        if not sub:
            raise AuthenticationError("Token missing valid subject claim.")

        raw_jti = claims.get("jti")
        jti = str(raw_jti).strip() if raw_jti is not None and str(raw_jti).strip() else None
        if self.settings.jwt_require_jti and not jti:
            raise AuthenticationError("Token missing required jti claim.")

        from src.app.auth.revocation import get_revocation_service
        from src.app.security.storage import SecurityStorageError

        revocation_service = get_revocation_service(self.settings)
        try:
            if await revocation_service.is_token_revoked(
                jti=jti,
                issuer=str(claims.get("iss") or ""),
                raw_token=token,
            ):
                raise AuthenticationError("Authentication token has been revoked.")
        except SecurityStorageError as exc:
            raise AuthenticationError("Token revocation check unavailable.") from exc

        tenant_id = str(claims.get("tenant_id") or claims.get("org_id") or sub).strip()
        roles = _extract_roles(claims)
        explicit_perms = _extract_explicit_permissions(claims)
        permissions = resolve_permissions(roles, explicit_perms)
        email = claims.get("email")

        return AuthenticatedUser(
            user_id=sub,
            tenant_id=tenant_id,
            roles=roles,
            permissions=permissions,
            email=str(email) if email else None,
            auth_method=mode,
        )
