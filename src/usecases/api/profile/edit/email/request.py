from sdk.security.model import Token
from pydantic import Field, field_validator
from model.account.account import normalized_email
from sdk.usecase import BaseUseCaseRequest


class ChangeEmailRequest(BaseUseCaseRequest):
    token: Token = Field(description="Access token")
    email: str = Field(description="New email address")

    @field_validator('email')
    @classmethod
    def email_must_be_rfc_valid(cls, email: str) -> str:
        return normalized_email(email)


class ConfirmEmailChangeRequest(BaseUseCaseRequest):
    confirmation_token: str = Field(description="Token of the link sent about the change")
