from pydantic import Field
from sdk.usecase.response import BaseUseCaseResponseData

class LoginResponse(BaseUseCaseResponseData):
    access_token: str = Field(description="Access token")
    token_type: str = Field(default="Bearer")
    refresh_token: str = Field(description="Refresh token")
