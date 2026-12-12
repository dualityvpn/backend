"""
Outbound proxy configuration models for XTLS.
"""

from ipaddress import IPv4Address
from typing import Optional, Dict, Any, List
from pydantic import Field, field_validator
from .base import XTLSBaseModel, ProtocolType, Address
from .stream import StreamSettingsObject


class ProxySettingsObject(XTLSBaseModel):
    """Outbound proxy settings for forwarding."""
    
    tag: str = Field(
        description="Tag of another outbound to forward data to"
    )
    
    transportLayer: bool = Field(
        default=False,
        description="Whether to use transport layer forwarding"
    )


class MuxObject(XTLSBaseModel):
    """Multiplexing configuration for outbound connections."""
    
    enabled: bool = Field(
        default=False,
        description="Whether to enable Mux forwarding"
    )
    
    concurrency: int = Field(
        default=8,
        description="Maximum concurrent connections (1-1024)"
    )
    
    xudp_concurrency: Optional[int] = Field(
        default=None,
        alias="xudpConcurrency",
        description="XUDP aggregate tunnel concurrency (1-1024)"
    )
    
    xudp_proxy_udp443: str = Field(
        default="reject",
        alias="xudpProxyUDP443",
        description="How to handle UDP/443 traffic (reject/allow/skip)"
    )


class TrojanServerObject(XTLSBaseModel):
    """One server of a Trojan outbound (Xray ``settings.servers[]``)."""

    address: str = Field(
        description="Host name the outbound dials"
    )

    port: int = Field(
        description="Server port"
    )

    password: str = Field(
        description="Trojan password"
    )

    email: str = Field(
        description="Account label the server counts traffic under"
    )

    ip_address: Optional[IPv4Address] = Field(
        default=None,
        description=(
            "IPv4 address of the host in `address`. Present only on an outbound the client dials "
            "itself (no proxySettings), so a client can connect without resolving the host name. "
            "Not an Xray key; Xray ignores it."
        )
    )


class TrojanSettingsObject(XTLSBaseModel):
    """Settings of a Trojan outbound."""

    servers: List[TrojanServerObject] = Field(
        description="Servers of the outbound"
    )

    def to_settings(self) -> Dict[str, Any]:
        """The JSON form ``OutboundObject.settings`` holds; an absent ``ip_address`` is left out."""
        return self.model_dump(mode="json", by_alias=True)


class OutboundObject(XTLSBaseModel):
    """
    Outbound proxy configuration object.
    
    Configures outgoing connections and the protocols they use.
    The first outbound serves as the main outbound for unmatched traffic.
    """
    
    send_through: Optional[Address] = Field(
        default=None,
        alias="sendThrough",
        description="IP address to use for sending data"
    )
    
    protocol: ProtocolType = Field(
        description="Outbound protocol type"
    )
    
    settings: Optional[Dict[str, Any]] = Field(
        default=None,
        description="Protocol-specific configuration"
    )
    
    tag: Optional[str] = Field(
        default=None,
        description="Unique identifier for this outbound"
    )
    
    stream_settings: Optional[StreamSettingsObject] = Field(
        default=None,
        alias="streamSettings",
        description="Transport layer configuration"
    )
    
    proxy_settings: Optional[ProxySettingsObject] = Field(
        default=None,
        alias="proxySettings",
        description="Outbound proxy configuration"
    )
    
    mux: Optional[MuxObject] = Field(
        default=None,
        description="Multiplexing configuration"
    )
    
    @field_validator('stream_settings', mode='before')
    @classmethod
    def validate_stream_settings(cls, v):
        """Convert dict to StreamSettingsObject if needed."""
        if v is None:
            return None
        if isinstance(v, dict):
            return StreamSettingsObject.from_dict(v)
        return v
