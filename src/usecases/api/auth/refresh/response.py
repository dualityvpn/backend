from pydantic import Field
from sdk.usecase.response import BaseUseCaseResponseData


class RefreshTokenResponse(BaseUseCaseResponseData):
    access_token: str = Field(default=None, description="Access token")
    refresh_token: str = Field(default=None, description="Refresh token")
