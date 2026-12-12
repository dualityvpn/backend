
from sdk.security.model import Token
from sdk.usecase import BaseUseCaseRequest
from sdk.geolocation import LocationInfo


class VPNAvailabilityV2Request(BaseUseCaseRequest):
    token: Token
    location: LocationInfo | None = None
    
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
