from sdk.security.model import Token
from sdk.usecase import BaseUseCaseRequest


class VPNAvailabilityRequest(BaseUseCaseRequest):
    token: Token
