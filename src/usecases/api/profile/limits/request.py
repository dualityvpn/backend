from sdk.security.model import Token
from pydantic import Field
from sdk.usecase import BaseUseCaseRequest


class GetLimitsRequest(BaseUseCaseRequest):
    token: Token = Field(description="Access token")
