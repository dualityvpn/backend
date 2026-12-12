"""
DNS configuration models for XTLS.
"""

from typing import Optional, List, Dict, Any, Union
from pydantic import Field
from .base import XTLSBaseModel, Address


class HostsEntry(XTLSBaseModel):
    """DNS hosts entry."""
    pass  # Can be extended based on specific DNS host mapping needs


class DnsServerObject(XTLSBaseModel):
    """DNS server configuration."""
    
    address: str = Field(
        description="DNS server address"
    )
    
    port: Optional[int] = Field(
        default=53,
        description="DNS server port"
    )
    
    domains: Optional[List[str]] = Field(
        default=None,
        description="List of domains to query from this server"
    )
    
    expect_ips: Optional[List[str]] = Field(
        default=None,
        alias="expectIPs",
        description="Expected IP ranges"
    )
    
    client_ip: Optional[str] = Field(
        default=None,
        alias="clientIP",
        description="Client IP to use for DNS queries"
    )
    
    skip_fallback: bool = Field(
        default=False,
        alias="skipFallback",
        description="Skip fallback to other DNS servers"
    )


class DnsObject(XTLSBaseModel):
    """
    DNS configuration object.
    
    Configures the built-in DNS server. System DNS will be used if not configured.
    """
    
    hosts: Optional[Dict[str, Union[str, List[str]]]] = Field(
        default=None,
        description="Static DNS mappings"
    )
    
    servers: Optional[List[Union[str, DnsServerObject]]] = Field(
        default=None,
        description="DNS servers configuration"
    )
    
    client_ip: Optional[str] = Field(
        default=None,
        alias="clientIP",
        description="Client IP for outbound DNS queries"
    )
    
    query_strategy: Optional[str] = Field(
        default=None,
        alias="queryStrategy",
        description="DNS query strategy (UseIP, UseIPv4, UseIPv6)"
    )
    
    disable_cache: bool = Field(
        default=False,
        alias="disableCache",
        description="Disable DNS caching"
    )
    
    disable_fallback: bool = Field(
        default=False,
        alias="disableFallback",
        description="Disable fallback to default DNS"
    )
    
    disable_fallback_if_match: bool = Field(
        default=False,
        alias="disableFallbackIfMatch",
        description="Disable fallback when domain matches"
    )
    
    tag: Optional[str] = Field(
        default=None,
        description="Tag for DNS outbound"
    )
