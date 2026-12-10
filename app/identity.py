"""The person the database says is calling. Not the person the request body claims."""

from dataclasses import dataclass
from uuid import UUID


@dataclass(frozen=True)
class Identity:
    id: UUID
    tenant_id: UUID
    email: str
    display_name: str
    role: str
    is_admin: bool
    tenant_name: str
