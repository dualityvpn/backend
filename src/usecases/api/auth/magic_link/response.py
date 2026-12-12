from pydantic import Field
from sdk.usecase.response import BaseUseCaseResponseData
from .constants import MagicLinkConstants


class GenerateMagicLinkResponse(BaseUseCaseResponseData):
    magic_token: str = Field(description="One-time magic link token")
    expires_in: int = Field(
        default=MagicLinkConstants.TOKEN_EXPIRATION_SECONDS,
        description="Token expiration time in seconds"
    )
