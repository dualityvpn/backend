from uuid import UUID
from typing import Optional
from model.account import UserDevice
from model.account.account import normalized_email, new_password_must_fit, PASSWORD_MIN_LENGTH, PASSWORD_MAX_BYTES
from pydantic import Field, field_validator
from sdk.usecase import BaseUseCaseRequest


class SignUpRequest(BaseUseCaseRequest):
    password: str = Field(
        description=f"User password, at least {PASSWORD_MIN_LENGTH} chars. and at most {PASSWORD_MAX_BYTES} bytes."
    )
    email: str = Field(description="Used as an username for Oauth2 authentication.")

    is_accepted_privacy_policy: bool = Field(
        default=False, description="Use must agree with privacy policy upon signing up"
    )
    is_accepted_tos: bool = Field(
        default=False, description="Use must agree with terms on use upon signing up"
    )
    is_accepted_bandwidth_policy: bool = Field(
        default=False, description="Use must agree with bandwidth policy upon signing up"
    )

    first_name: str | None = Field(default=None, description="User first name")
    last_name: str | None = Field(default=None, description="User last name")
    fingerprint: str | None = Field(default="Unknown")

    device: UserDevice | None = Field(default=None, description="User device")
    referral_code: Optional[str] = Field(default=None, description="Optional referral code")
    referrer_user_id: Optional[UUID] = Field(default=None, description="Optional referrer user ID")

    @field_validator('email')
    @classmethod
    def email_must_be_rfc_valid(cls, email: str) -> str:
        return normalized_email(email)

    @field_validator('password')
    @classmethod
    def password_must_fit(cls, password: str) -> str:
        return new_password_must_fit(password)

    def device_repr(self) -> str:
        return self.device.repr() if self.device else "unknown device"


class ChallengeRequest(BaseUseCaseRequest):
    challenge_id: UUID | str

    @classmethod
    @field_validator('challenge_id', mode="before")
    def validate_uuid(cls, challenge_id: str | UUID) -> UUID:
        return UUID(challenge_id)
