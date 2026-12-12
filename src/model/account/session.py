from uuid import UUID, uuid4
from pydantic import Field
from datetime import datetime
from sdk.domain import BaseDomain
from .scopes import AccessScopes


class UserSession(BaseDomain):

    @classmethod
    def identity(cls) -> str:
        return "sessions"

    uuid: UUID
    user_uuid: UUID
    token_uuid: UUID
    fingerprint: str
    is_active: bool
    last_active: datetime = Field(default_factory=datetime.now)
    scopes: list[AccessScopes]

    @classmethod
    def new(
            cls,
            user_uuid: UUID,
            fingerprint: str,
            scopes: list[AccessScopes]
    ) -> "UserSession":
        return cls(
            uuid=uuid4(),
            token_uuid=uuid4(),
            user_uuid=user_uuid,
            is_active=True,
            fingerprint=fingerprint,
            scopes=scopes
        )
