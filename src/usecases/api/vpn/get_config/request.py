from uuid import UUID
from sdk.security.model import Token
from sdk.usecase import BaseUseCaseRequest


class VPNGetConfigRequest(BaseUseCaseRequest):
    id: UUID
    token: Token
