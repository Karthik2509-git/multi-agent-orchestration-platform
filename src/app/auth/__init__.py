"""Authentication, RBAC authorization, and resource ownership package."""

from src.app.auth.dependencies import (
    clear_auth_caches,
    get_current_user,
    require_permission,
    require_role,
)
from src.app.auth.models import (
    ROLE_PERMISSIONS,
    AuthenticatedUser,
    Permission,
    Role,
    resolve_permissions,
)
from src.app.auth.ownership import (
    OwnershipRecord,
    OwnershipService,
    get_ownership_service,
    reset_ownership_service,
    verify_resource_access,
)
from src.app.auth.providers import (
    AuthenticationError,
    OIDCJWTValidator,
    TokenValidator,
)
from src.app.auth.revocation import (
    TokenRevocationService,
    get_revocation_service,
    reset_revocation_service,
)

__all__ = [
    "AuthenticationError",
    "AuthenticatedUser",
    "OIDCJWTValidator",
    "OwnershipRecord",
    "OwnershipService",
    "Permission",
    "ROLE_PERMISSIONS",
    "Role",
    "TokenRevocationService",
    "TokenValidator",
    "clear_auth_caches",
    "get_current_user",
    "get_ownership_service",
    "get_revocation_service",
    "require_permission",
    "require_role",
    "reset_ownership_service",
    "reset_revocation_service",
    "resolve_permissions",
    "verify_resource_access",
]
