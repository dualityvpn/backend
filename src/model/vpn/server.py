from uuid import UUID
from pydantic import Field
from pydantic.networks import IPv4Address   # noqa
from sdk.domain import BaseDomain
from .protocols import VPNProtocol


class VPNXrayDualityTrojanMode(BaseDomain):
    proto: VPNProtocol = VPNProtocol.trojan
    mode: VPNProtocol = VPNProtocol.tls
    ws_path: str = Field(description="VPN Connection ws path")


class VPNXRAYDualityNodeManagement(BaseDomain):
    server_id: UUID = Field(default_factory=UUID)
    address: IPv4Address = Field(description="IP Address")
    domain_name: str = Field(description="DIRECT domain name")
    cdn_domain_name: str = Field(description="CDN domain name")
    api_path: str = Field(default="httpapi")
    user: str = Field(description="REST API Admin user")
    password: str = Field(description="REST API Password")
    port: int = Field(default=443)
    mode: VPNXrayDualityTrojanMode


class VPNShadowSocksOutlineManagement(BaseDomain):
    api_key: str = Field(description="REST API access key")
    api_port: int = Field(description="REST API port number")
    api_page: str = Field(description="REST API page postfix (key)")

    host_name: str = Field(description="Virtual Machine host name")
    address: IPv4Address = Field(description="IP Address")
    keys_port: int = Field(description="Client access port")

    @property
    def api_url(self) -> str:
        return f"https://{self.address}:{self.api_port}/{self.api_page}"


class VPNServer(BaseDomain):

    @classmethod
    def identity(cls) -> str:
        return "servers"

    uuid: UUID
    protocol: VPNProtocol
    server: VPNShadowSocksOutlineManagement | VPNXRAYDualityNodeManagement
    is_premium: bool = Field(default=False)
    country_code: str | None = Field(default=None)
    is_bridge: bool = Field(default=False)
    is_available: bool = Field(default=False)
    is_deployed: bool = Field(default=False)
