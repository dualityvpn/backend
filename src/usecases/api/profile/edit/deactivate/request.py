from sdk.security.model import Token
from pydantic import Field
from sdk.usecase import BaseUseCaseRequest


class DeactivateAccountRequest(BaseUseCaseRequest):
    token: Token = Field(description="Access token")
