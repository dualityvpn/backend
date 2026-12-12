from uuid import UUID
from pydantic import Field
from model.account import LegalInfo
from sdk.usecase.response import BaseUseCaseResponseData


class TelegramAccountResponse(BaseUseCaseResponseData):
    user_id: UUID = Field(description="Duality account of the Telegram user")
    is_new_account: bool = Field(description="The account was created by this request")
    legal: LegalInfo = Field(description="Policies the account has accepted so far")


class EnsureTelegramAccountResponse(TelegramAccountResponse):
    """Internal (the bot's webhook): the acquisition tag is not shown to the user."""
    signup_source: str | None = Field(
        default=None, description="The first start parameter the account entered with; null when there was none"
    )


class TelegramLoginResponse(TelegramAccountResponse):
    access_token: str = Field(description="Access token for the user")
    refresh_token: str = Field(description="Refresh token for the user")
    token_type: str = Field(default="Bearer")
