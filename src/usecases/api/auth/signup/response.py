from pydantic import Field
from sdk.usecase.response import BaseUseCaseResponseData


class SignUpResponse(BaseUseCaseResponseData):
    require_challenge: bool = Field(description="User required to proceed challenge with email")
    access_token: str | None = Field(default=None, description="Access token, if challenge not needed")
    refresh_token: str | None = Field(default=None, description="Access token, if challenge not needed")
