from pydantic import Field
from pydantic.networks import IPv4Address
from uuid import UUID
from sdk.security.model import Token
from sdk.usecase import BaseUseCaseRequest
from sdk.geolocation import LocationInfo
from ...base import Routing, RouteRule, RoutingMode


class VPNGetConfigV2Request(BaseUseCaseRequest):
    group_id: UUID
    token: Token
    rules: list[RouteRule] = Field(default_factory=list)
    routing: Routing = Field(default_factory=Routing)
    dns: list[IPv4Address] = Field(default_factory=list)
    resolve_dns: bool = Field(default=True)
    location: LocationInfo | None = None

    requested_region: str | None = Field(default=None)
    
    @property
    def country_code(self) -> str:
        """Get country code from location info"""
        return self.location.country_code if self.location else "UNKNOWN"
    
    @property
    def isp(self) -> str:
        """Get ISP name from location info"""
        return self.location.isp if self.location else "UNKNOWN"
    
    @property
    def is_mobile_isp(self) -> bool:
        """Check if ISP is mobile operator"""
        return self.location.is_mobile_isp if self.location else False

    def is_exclusive(self) -> bool:
        if not self.requested_region:
            return False
        return self.routing and all((
            self.routing.mode == RoutingMode.EXCLUSIVE,
            self.requested_region not in self.routing.flat_routes()
        ))
