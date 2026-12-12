from model.vpn.access import VPNOutlineClientConfig
from sdk.usecase import BaseUseCaseResponseData, BaseUseCaseResponseRootData
from model.vpn.protocols import VPNProtocol


class VPNSingleOutboundConfig(BaseUseCaseResponseData):
    protocol: VPNProtocol
    settings: VPNOutlineClientConfig | dict     # TODO Remove after removing trojan mocks
    tag: str


class VPNGetConfigResponse(
    BaseUseCaseResponseRootData[list[VPNSingleOutboundConfig]]
):
    pass
