from uuid import UUID
from sdk.usecase import BaseUseCaseRequest
from pydantic import BaseModel, Field


class FirebaseLoginRequest(BaseUseCaseRequest):
    id_token: str = Field(description="user ID token")
    fingerprint: str | None = Field(default=None, description="user Fingerprint")
    referral_code: str | None = Field(default=None, description="Optional referral code")
    referrer_user_id: UUID | None = Field(default=None, description="Optional referrer user ID")
    