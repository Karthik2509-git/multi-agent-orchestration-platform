"""Authentication token revocation endpoints."""

from typing import Optional

import jwt
from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field, field_validator

from src.app.auth.dependencies import _extract_token_from_request, get_current_user
from src.app.auth.models import AuthenticatedUser
from src.app.auth.providers import AuthenticationError
from src.app.auth.revocation import get_revocation_service
from src.app.core.config import Settings, get_settings
from src.app.security.storage import SecurityStorageError

router = APIRouter()


class TokenRevokeRequest(BaseModel):
    """Optional explicit revocation target (Admin-only when targeting another token's jti)."""

    jti: Optional[str] = Field(default=None, description="Target token identifier to revoke")
    issuer: Optional[str] = Field(default=None, description="Optional token issuer claim")
    exp: Optional[int] = Field(default=None, description="Optional token expiration epoch")

    @field_validator("jti")
    @classmethod
    def validate_jti_not_blank(cls, v: Optional[str]) -> Optional[str]:
        if v is not None and not v.strip():
            raise ValueError("jti must be a non-empty identifier when supplied.")
        return v.strip() if v is not None else None


class TokenRevokeResponse(BaseModel):
    """Response confirming token revocation registration."""

    status: str = "revoked"
    ttl_seconds: int


@router.post(
    "/revoke",
    response_model=TokenRevokeResponse,
    status_code=status.HTTP_200_OK,
    summary="Revoke Access Token",
    description="Revoke the active bearer/cookie access token or (for Admins) an explicit jti.",
)
async def revoke_access_token(
    request: Request,
    payload: Optional[TokenRevokeRequest] = None,
    current_user: AuthenticatedUser = Depends(get_current_user),
    settings: Settings = Depends(get_settings),
) -> TokenRevokeResponse:
    """Record token revocation until token expiry without storing raw JWTs."""
    revocation_service = get_revocation_service(settings)
    try:
        if payload and payload.jti is not None:
            if not current_user.is_admin:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="Forbidden: only admins may revoke explicit token identifiers.",
                )
            mode = settings.auth_mode.strip().lower()
            configured_issuer = (
                settings.oidc_issuer if mode == "oidc" else settings.jwt_issuer
            ) or None
            effective_issuer = payload.issuer if payload.issuer is not None else configured_issuer
            ttl = await revocation_service.revoke_token(
                jti=payload.jti,
                issuer=effective_issuer,
                exp=payload.exp,
            )
            return TokenRevokeResponse(ttl_seconds=ttl)

        raw_token = _extract_token_from_request(request, settings.auth_cookie_name)
        if not raw_token:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="No active bearer or cookie token found to revoke.",
            )
        # Token was already cryptographically verified by get_current_user; extract jti/iss/exp
        claims = jwt.decode(
            raw_token,
            options={"verify_signature": False, "verify_exp": False},
        )
        ttl = await revocation_service.revoke_token(
            jti=claims.get("jti"),
            issuer=claims.get("iss"),
            raw_token=raw_token,
            exp=claims.get("exp"),
        )
        return TokenRevokeResponse(ttl_seconds=ttl)
    except HTTPException:
        raise
    except (AuthenticationError, jwt.PyJWTError) as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Malformed token cannot be revoked.",
        ) from exc
    except SecurityStorageError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Token revocation service temporarily unavailable.",
        ) from exc
