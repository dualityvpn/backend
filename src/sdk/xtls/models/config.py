"""
Main XTLS configuration model.
"""

from typing import Optional, List, Dict, Any
from pydantic import Field, field_validator
from .base import XTLSBaseModel
from .log import LogObject
from .api import ApiObject
from .dns import DnsObject
from .routing import RoutingObject
from .policy import PolicyObject
from .inbound import InboundObject
from .outbound import OutboundObject
from .transport import TransportObject
from .stats import StatsObject
from .reverse import ReverseObject
from .fakedns import FakeDnsObject
from .metrics import MetricsObject
from .observatory import ObservatoryObject, BurstObservatoryObject


class XTLSConfig(XTLSBaseModel):
    """
    Main XTLS configuration object.
    
    Represents the complete XTLS configuration structure for both client and server.
    """
    
    log: Optional[LogObject] = Field(
        default=None,
        description="Log configuration"
    )
    
    api: Optional[ApiObject] = Field(
        default=None,
        description="API interface configuration"
    )
    
    dns: Optional[DnsObject] = Field(
        default=None,
        description="Built-in DNS server configuration"
    )
    
    routing: Optional[RoutingObject] = Field(
        default=None,
        description="Routing configuration"
    )
    
    policy: Optional[PolicyObject] = Field(
        default=None,
        description="Local policy configuration"
    )
    
    inbounds: Optional[List[InboundObject]] = Field(
        default=None,
        description="Inbound connection configurations"
    )
    
    outbounds: Optional[List[OutboundObject]] = Field(
        default=None,
        description="Outbound connection configurations"
    )
    
    transport: Optional[TransportObject] = Field(
        default=None,
        description="Transport layer configuration"
    )
    
    stats: Optional[StatsObject] = Field(
        default=None,
        description="Traffic statistics configuration"
    )
    
    reverse: Optional[ReverseObject] = Field(
        default=None,
        description="Reverse proxy configuration"
    )
    
    fakedns: Optional[FakeDnsObject] = Field(
        default=None,
        description="FakeDNS configuration"
    )
    
    metrics: Optional[MetricsObject] = Field(
        default=None,
        description="Metrics configuration"
    )
    
    observatory: Optional[ObservatoryObject] = Field(
        default=None,
        description="Connection observation configuration"
    )
    
    burst_observatory: Optional[BurstObservatoryObject] = Field(
        default=None,
        alias="burstObservatory",
        description="Concurrent connection observation configuration"
    )
    
    @field_validator('inbounds')
    @classmethod
    def validate_inbounds(cls, v):
        """Validate inbound configurations."""
        if v is not None:
            tags = []
            for inbound in v:
                if inbound.tag:
                    if inbound.tag in tags:
                        raise ValueError(f"Duplicate inbound tag: {inbound.tag}")
                    tags.append(inbound.tag)
        return v
    
    @field_validator('outbounds')
    @classmethod
    def validate_outbounds(cls, v):
        """Validate outbound configurations."""
        if v is not None:
            if len(v) == 0:
                raise ValueError("At least one outbound must be configured")
            
            tags = []
            for outbound in v:
                if outbound.tag:
                    if outbound.tag in tags:
                        raise ValueError(f"Duplicate outbound tag: {outbound.tag}")
                    tags.append(outbound.tag)
        return v
    
    def to_json(self, indent: Optional[int] = None) -> str:
        """Export configuration as JSON string."""
        import json
        data = self.model_dump(by_alias=True, exclude_none=True)
        return json.dumps(data, indent=indent)
    
    def to_dict(self) -> Dict[str, Any]:
        """Export configuration as dictionary."""
        return self.model_dump(by_alias=True, exclude_none=True)
    
    @classmethod
    def from_json(cls, json_str: str) -> "XTLSConfig":
        """Create configuration from JSON string."""
        import json
        data = json.loads(json_str)
        return cls.model_validate(data)
    
    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "XTLSConfig":
        """Create configuration from dictionary."""
        return cls.model_validate(data)
    
    def is_client_config(self) -> bool:
        """Check if this is primarily a client configuration."""
        if not self.inbounds or not self.outbounds:
            return False
        
        # Client typically has local listening inbounds and remote outbounds
        has_local_inbound = any(
            inbound.protocol in ["http", "socks"] 
            for inbound in self.inbounds
        )
        
        has_proxy_outbound = any(
            outbound.protocol in ["vless", "vmess", "trojan", "shadowsocks"]
            for outbound in self.outbounds
        )
        
        return has_local_inbound and has_proxy_outbound
    
    def is_server_config(self) -> bool:
        """Check if this is primarily a server configuration."""
        if not self.inbounds:
            return False
        
        # Server typically has proxy protocol inbounds
        has_proxy_inbound = any(
            inbound.protocol in ["vless", "vmess", "trojan", "shadowsocks"]
            for inbound in self.inbounds
        )
        
        return has_proxy_inbound
