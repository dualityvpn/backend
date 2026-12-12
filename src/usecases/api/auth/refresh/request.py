from sdk.security.model import Token
from pydantic import Field
from sdk.usecase import BaseUseCaseRequest


class RefreshTokenRequest(BaseUseCaseRequest):
    token: Token = Field(description="Refresh token")
