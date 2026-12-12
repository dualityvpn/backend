from pydantic import Field, field_validator
from model.account.account import trimmed_email
from sdk.usecase import BaseUseCaseRequest


class RestorePasswordRequest(BaseUseCaseRequest):
    email: str

    @field_validator('email')
    @classmethod
    def email_must_be_trimmed(cls, email: str) -> str:
        return trimmed_email(email)


class ConfirmPasswordResetRequest(BaseUseCaseRequest):
    confirmation_token: str = Field(description="Token of the link sent about the reset")
