from uuid import UUID
from datetime import datetime
from pydantic import BaseModel
from model.account import UserType, LegalInfo
from sdk.usecase.response import BaseUseCaseResponseData


class ProfileSubscription(BaseModel):
    is_premium: bool
    active_until: datetime | None
    is_lifetime: bool
    access_level_id: str | None = None

class GetProfileResponse(BaseUseCaseResponseData):
    user_id: UUID
    email: str
    # False for an account registered through Telegram that has not set an email:
    # `email` is then a placeholder, not an address to show or write to.
    has_email: bool = True
    telegram_id: int | None = None
    is_verified: bool
    type: UserType
    status: ProfileSubscription
    legal: LegalInfo
