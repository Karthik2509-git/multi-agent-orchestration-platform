"""Authentication, RBAC permissions, and authenticated principal models."""

from enum import Enum
from typing import Dict, FrozenSet, Optional

from pydantic import BaseModel, ConfigDict, Field


class Role(str, Enum):
    """Supported application authorization roles."""

    ADMIN = "admin"
    OPERATOR = "operator"


class Permission(str, Enum):
    """Fine-grained RBAC permissions across platform endpoints and tools."""

    AGENT_RUN = "agent:run"
    ORCHESTRATION_RUN = "orchestration:run"
    ORCHESTRATION_REPLAY = "orchestration:replay"
    THREAD_READ = "thread:read"
    KNOWLEDGE_READ = "knowledge:read"
    KNOWLEDGE_WRITE = "knowledge:write"
    KNOWLEDGE_DELETE = "knowledge:delete"
    MEMORY_READ = "memory:read"
    MEMORY_WRITE = "memory:write"
    MEMORY_DELETE = "memory:delete"
    MEMORY_CONSOLIDATE = "memory:consolidate"
    HITL_INSPECT = "hitl:inspect"
    HITL_DECIDE = "hitl:decide"
    HITL_TAKEOVER = "hitl:takeover"
    MCP_READ = "mcp:read"
    MCP_EXECUTE = "mcp:execute"
    SYSTEM_READ = "system:read"
    SENSITIVE_TOOL_EXECUTE = "tool:sensitive"


ROLE_PERMISSIONS: Dict[Role, FrozenSet[Permission]] = {
    Role.ADMIN: frozenset(Permission),
    Role.OPERATOR: frozenset(
        {
            Permission.AGENT_RUN,
            Permission.ORCHESTRATION_RUN,
            Permission.THREAD_READ,
            Permission.KNOWLEDGE_READ,
            Permission.MEMORY_READ,
            Permission.MEMORY_WRITE,
            Permission.MEMORY_DELETE,
            Permission.HITL_INSPECT,
            Permission.HITL_DECIDE,
            Permission.MCP_READ,
            Permission.SYSTEM_READ,
        }
    ),
}


class AuthenticatedUser(BaseModel):
    """Verified identity and authorization context for the active request."""

    model_config = ConfigDict(frozen=True)

    user_id: str = Field(..., min_length=1, description="Verified subject identifier (sub)")
    tenant_id: str = Field(default="default", min_length=1, description="Tenant/org boundary ID")
    roles: FrozenSet[Role] = Field(default_factory=frozenset)
    permissions: FrozenSet[Permission] = Field(default_factory=frozenset)
    email: Optional[str] = None
    auth_method: str = Field(default="jwt", description="jwt | oidc | dev")

    @property
    def is_admin(self) -> bool:
        return Role.ADMIN in self.roles

    def has_role(self, role: Role) -> bool:
        return role in self.roles

    def has_permission(self, permission: Permission) -> bool:
        return permission in self.permissions


def resolve_permissions(
    roles: FrozenSet[Role],
    explicit_permissions: Optional[FrozenSet[Permission]] = None,
) -> FrozenSet[Permission]:
    """Derive effective permission set from assigned roles plus valid explicit grants."""
    perms = set()
    for role in roles:
        perms.update(ROLE_PERMISSIONS.get(role, frozenset()))
    if explicit_permissions:
        perms.update(explicit_permissions)
    return frozenset(perms)
