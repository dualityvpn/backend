from sdk.security.model import Token
from pydantic import Field
from sdk.usecase import BaseUseCaseRequest


class GetProfileRequest(BaseUseCaseRequest):
    token: Token = Field(description="Access token")
