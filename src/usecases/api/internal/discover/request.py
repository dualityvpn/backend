from pydantic import Field, field_validator
from model.vpn.protocols import VPNProtocol
from model.vpn.server import VPNShadowSocksOutlineManagement, VPNServer
from sdk.usecase import BaseUseCaseRequest
from settings import Settings


class BaseDiscoverRequest:
    ...


class DiscoverVPNOutlineRequest(BaseDiscoverRequest, VPNShadowSocksOutlineManagement):
    pass


class DiscoverVPNDualityXrayRequest(BaseDiscoverRequest, VPNServer):
    pass


class DiscoverVPNServerRequest(BaseUseCaseRequest):
    access_key: str = Field(description="Validation key to ensure VPN server is legit")
    protocol: VPNProtocol
    is_bridge: bool = Field(default=False, description="Is the server purposed as a bridge server")
    discovery_request: DiscoverVPNOutlineRequest | DiscoverVPNDualityXrayRequest

    @classmethod
    @field_validator('access_key')
    def mangled_validator(cls, key: str) -> str:
        if key != Settings.DISCOVERY_KEY:
            raise ValueError("Who are you?")
        return key
