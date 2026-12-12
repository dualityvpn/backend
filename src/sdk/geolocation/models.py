from dataclasses import dataclass
from typing import Optional


@dataclass
class LocationInfo:
    """Location information extracted from IP address"""
    country_code: str
    isp: str
    is_mobile_isp: bool
    ip_address: str

    @classmethod
    def default(cls, ip_address: str = "unknown") -> "LocationInfo":
        """Create default location info for unknown/private IPs"""
        return cls(
            country_code="UNKNOWN",
            isp="UNKNOWN",
            is_mobile_isp=False,
            ip_address=ip_address
        )
