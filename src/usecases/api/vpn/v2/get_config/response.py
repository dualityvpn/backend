from typing import Union
from uuid import UUID
from pydantic.networks import IPvAnyAddress
from model.vpn.access import VPNOutlineClientConfig
from pydantic import Field
from sdk.usecase import BaseUseCaseResponseData
from model.vpn.protocols import VPNProtocol


class BaseRule(BaseUseCaseResponseData):
    target: str


class ExternalRule(BaseRule):
    # "mmdb:cn" / "site:cn"
    external: list[str]


class GeoIPRule(BaseRule):
    geoip: list[str]


class IPRule(BaseRule):
    # ["8.8.8.8", "1.1.1.1"]
    ip: list[str]


class DomainRule(BaseRule):
    # google.com
    domain_suffix: list[str] = Field(alias="domainSuffix")


class DomainKeywordRule(BaseRule):
    # google
    domain_keyword: list[str] = Field(alias="domainKeyword")


_TRULE = Union[
    ExternalRule | GeoIPRule | DomainRule | DomainKeywordRule
    ]


class RouterConfig(BaseUseCaseResponseData):
    rules: list[_TRULE] = Field(default_factory=list)
    domain_resolve: bool = Field(default=True, alias="domainResolve")


class DNSServers(BaseUseCaseResponseData):
    servers: list[IPvAnyAddress]


class BaseOutboundConfig(BaseUseCaseResponseData):
    protocol: VPNProtocol
    tag: str


class VPNSingleOutboundConfig(BaseOutboundConfig):
    settings: VPNOutlineClientConfig | dict  # TODO Remove after removing trojan mocks


class VPNGetConfigV2Response(BaseUseCaseResponseData):
    outbounds: list[BaseOutboundConfig | VPNSingleOutboundConfig]
    dns: DNSServers | None = None
    router: RouterConfig = Field(default_factory=RouterConfig)
    config_id: UUID = Field(description="Configuration id for monitoring and reports")

    def add_gateway(self, gateway: BaseOutboundConfig | VPNSingleOutboundConfig, main: bool = False):
        if gateway in self.outbounds:
            self.outbounds.remove(gateway)
        if main:
            self.outbounds.insert(0, gateway)
            return
        self.outbounds.append(gateway)
