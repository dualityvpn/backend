from sdk.security.model import Token
from pydantic import Field, field_validator
from model.account.account import new_password_must_fit
from sdk.usecase import BaseUseCaseRequest


class ChangePasswordRequest(BaseUseCaseRequest):
    token: Token = Field(description="Access token")
    password: str = Field(description="Current password")
    new_password: str = Field(description="New password")
    confirm_password: str = Field(description="Confirm new password")

    @field_validator('new_password')
    @classmethod
    def password_must_fit(cls, new_password: str) -> str:
        return new_password_must_fit(new_password)
