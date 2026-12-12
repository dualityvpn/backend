from pydantic import Field, field_validator
from model.account.account import trimmed_email
from sdk.usecase import BaseUseCaseRequest


class LoginRequest(BaseUseCaseRequest):
    email: str
    password: str
    fingerprint: str = Field(description="Session fingerprint", default="Unknown session")

    @field_validator('email')
    @classmethod
    def email_must_be_trimmed(cls, email: str) -> str:
        return trimmed_email(email)
