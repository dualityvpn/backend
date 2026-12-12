from pydantic import Field
from sdk.usecase import BaseUseCaseRequest


class PolicyAcceptance(BaseUseCaseRequest):
    """
    What the user accepted in the client that sends the request. Each flag is
    stored only when it is True; a False (or omitted) flag changes nothing, so an
    acceptance is never recorded without the client saying so and never withdrawn.
    """
    is_accepted_tos: bool = Field(default=False, description="Terms of service accepted")
    is_accepted_privacy_policy: bool = Field(default=False, description="Privacy policy accepted")
    is_accepted_bandwidth_policy: bool = Field(default=False, description="Bandwidth policy accepted")


class TelegramLoginRequest(PolicyAcceptance):
    init_data: str = Field(description="Telegram.WebApp.initData, as received by the Mini App")
    fingerprint: str | None = Field(default=None, description="Client fingerprint for the session")


class EnsureTelegramAccountRequest(PolicyAcceptance):
    telegram_id: int = Field(gt=0, description="Telegram user id, as the bot received it from Telegram")
    language_code: str | None = Field(default=None, max_length=35, description="Telegram language_code of the user")
    signup_source: str | None = Field(
        default=None,
        description="The start parameter of the deep link the user entered the bot with (t.me/<bot>?start=<tag>)",
    )
