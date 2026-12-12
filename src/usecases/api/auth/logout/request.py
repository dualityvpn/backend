from sdk.security.model import Token
from sdk.usecase import BaseUseCaseRequest


class LogoutRequest(BaseUseCaseRequest):
    token: Token
