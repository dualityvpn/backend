"""
FakeDNS configuration models for XTLS.
"""

from typing import Optional, List
from pydantic import Field
from .base import XTLSBaseModel


class FakeDnsObject(XTLSBaseModel):
    """
    FakeDNS configuration object.
    
    Can be used with transparent proxy to obtain actual domains.
    """
    
    ip_pool: Optional[str] = Field(
        default=None,
        alias="ipPool",
        description="IP pool for fake DNS responses"
    )
    
    ip_pool_size: Optional[int] = Field(
        default=None,
        alias="ipPoolSize",
        description="Size of the IP pool"
    )
    
    pool_size: Optional[int] = Field(
        default=None,
        alias="poolSize",
        description="Pool size (alias for ip_pool_size)"
    )
    
    # IPv6 support
    ipv6_pool: Optional[str] = Field(
        default=None,
        alias="ipv6Pool",
        description="IPv6 pool for fake DNS responses"
    )
    
    ipv6_pool_size: Optional[int] = Field(
        default=None,
        alias="ipv6PoolSize",
        description="Size of the IPv6 pool"
    )
