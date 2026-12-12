from uuid import UUID
from pydantic import Field, field_validator
from model.vpn.protocols import VPNProtocol
from sdk.usecase import BaseUseCaseRequest
from settings import Settings


class SubscribeDualityNodesListRequest(BaseUseCaseRequest):
    access_key: str = Field(description="Validation key to ensure request is legit")

    @classmethod
    @field_validator('access_key')
    def mangled_validator(cls, key: str) -> str:
        if key != Settings.DISCOVERY_KEY:
            raise ValueError("Who are you?")
        return key
