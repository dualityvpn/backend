"""
Transport configuration models for XTLS.
"""

from typing import Optional, Dict, Any, Union
from pydantic import Field, validator
from enum import Enum
from .base import XTLSBaseModel


class HeaderType(str, Enum):
    """mKCP header obfuscation types."""
    NONE = "none"
    SRTP = "srtp"
    UTP = "utp"
    WECHAT_VIDEO = "wechat-video"
    DTLS = "dtls"
    WIREGUARD = "wireguard"


class TcpHeaderObject(XTLSBaseModel):
    """TCP header configuration for HTTP obfuscation."""
    
    type: str = Field(
        default="none",
        description="Header type, 'none' or 'http'"
    )
    
    request: Optional[Dict[str, Any]] = Field(
        default=None,
        description="HTTP request configuration"
    )
    
    response: Optional[Dict[str, Any]] = Field(
        default=None,
        description="HTTP response configuration"
    )


class TcpSettingsObject(XTLSBaseModel):
    """TCP transport settings."""
    
    accept_proxy_protocol: bool = Field(
        default=False,
        alias="acceptProxyProtocol",
        description="Accept PROXY protocol (inbound only)"
    )
    
    header: Optional[TcpHeaderObject] = Field(
        default=None,
        description="TCP header configuration"
    )


class KcpHeaderObject(XTLSBaseModel):
    """mKCP header obfuscation configuration."""
    
    type: HeaderType = Field(
        default=HeaderType.NONE,
        description="Type of header obfuscation"
    )


class KcpSettingsObject(XTLSBaseModel):
    """mKCP transport settings."""
    
    mtu: int = Field(
        default=1350,
        description="Maximum transmission unit (576-1460)",
        ge=576,
        le=1460
    )
    
    tti: int = Field(
        default=50,
        description="Transmission time interval in ms (10-100)",
        ge=10,
        le=100
    )
    
    uplink_capacity: int = Field(
        default=5,
        alias="uplinkCapacity",
        description="Uplink capacity in MB/s",
        ge=0
    )
    
    downlink_capacity: int = Field(
        default=20,
        alias="downlinkCapacity", 
        description="Downlink capacity in MB/s",
        ge=0
    )
    
    congestion: bool = Field(
        default=False,
        description="Enable congestion control"
    )
    
    read_buffer_size: int = Field(
        default=2,
        alias="readBufferSize",
        description="Read buffer size in MB",
        ge=1
    )
    
    write_buffer_size: int = Field(
        default=2,
        alias="writeBufferSize",
        description="Write buffer size in MB", 
        ge=1
    )
    
    header: Optional[KcpHeaderObject] = Field(
        default=None,
        description="Header obfuscation configuration"
    )
    
    seed: Optional[str] = Field(
        default=None,
        description="Obfuscation seed for AES-128-GCM"
    )


class WebSocketSettingsObject(XTLSBaseModel):
    """WebSocket transport settings."""
    
    accept_proxy_protocol: bool = Field(
        default=False,
        alias="acceptProxyProtocol",
        description="Accept PROXY protocol (inbound only)"
    )
    
    path: str = Field(
        default="/",
        description="WebSocket path. Can include 'ed' query for early data"
    )
    
    host: str = Field(
        default="",
        description="Host header value"
    )
    
    headers: Optional[Dict[str, str]] = Field(
        default=None,
        description="Custom HTTP headers"
    )


class HttpSettingsObject(XTLSBaseModel):
    """HTTP/2 transport settings."""
    
    host: Optional[Union[str, list[str]]] = Field(
        default=None,
        description="Host header value(s)"
    )
    
    path: str = Field(
        default="/",
        description="HTTP path"
    )
    
    method: str = Field(
        default="PUT",
        description="HTTP method"
    )
    
    headers: Optional[Dict[str, Union[str, list[str]]]] = Field(
        default=None,
        description="Custom HTTP headers"
    )


class GrpcSettingsObject(XTLSBaseModel):
    """gRPC transport settings."""
    
    service_name: str = Field(
        default="",
        alias="serviceName",
        description="gRPC service name"
    )
    
    multi_mode: bool = Field(
        default=False,
        alias="multiMode",
        description="Enable multi-mode (experimental)"
    )
    
    idle_timeout: Optional[int] = Field(
        default=None,
        alias="idle_timeout",
        description="Idle timeout in seconds (min 10, recommended 60+)",
        ge=10
    )
    
    health_check_timeout: int = Field(
        default=20,
        alias="health_check_timeout",
        description="Health check timeout in seconds",
        ge=1
    )
    
    permit_without_stream: bool = Field(
        default=False,
        alias="permit_without_stream",
        description="Allow health checks without sub-connections"
    )
    
    initial_windows_size: int = Field(
        default=0,
        alias="initial_windows_size",
        description="Initial h2 stream window size (0=disabled, >65535=disable dynamic window)",
        ge=0
    )


class QuicSettingsObject(XTLSBaseModel):
    """QUIC transport settings."""
    
    security: str = Field(
        default="none",
        description="QUIC security type"
    )
    
    key: str = Field(
        default="",
        description="QUIC key"
    )
    
    header: Optional[Dict[str, Any]] = Field(
        default=None,
        description="QUIC header configuration"
    )


class HttpUpgradeSettingsObject(XTLSBaseModel):
    """HTTP Upgrade transport settings."""
    
    accept_proxy_protocol: bool = Field(
        default=False,
        alias="acceptProxyProtocol",
        description="Accept PROXY protocol (inbound only)"
    )
    
    path: str = Field(
        default="/",
        description="HTTP path. Can include 'ed' query for early data"
    )
    
    host: str = Field(
        default="",
        description="Host header value"
    )
    
    headers: Optional[Dict[str, str]] = Field(
        default=None,
        description="Custom HTTP headers"
    )


class XhttpSettingsObject(XTLSBaseModel):
    """XHTTP transport settings."""
    
    path: str = Field(
        default="/",
        description="XHTTP path"
    )
    
    host: str = Field(
        default="",
        description="Host header value"
    )
    
    headers: Optional[Dict[str, str]] = Field(
        default=None,
        description="Custom HTTP headers"
    )
    
    mode: str = Field(
        default="auto",
        description="XHTTP mode"
    )


class GunSettingsObject(XTLSBaseModel):
    """gRPC-Web (Gun) transport settings."""
    
    service_name: str = Field(
        default="",
        alias="serviceName", 
        description="gRPC-Web service name"
    )
    
    multi_mode: bool = Field(
        default=False,
        alias="multiMode",
        description="Enable multi-mode"
    )


class TransportObject(XTLSBaseModel):
    """
    Transport configuration object.
    
    Configures how XTLS establishes and uses network connections to other servers.
    """
    
    tcp_settings: Optional[TcpSettingsObject] = Field(
        default=None,
        alias="tcpSettings",
        description="TCP transport settings"
    )
    
    kcp_settings: Optional[KcpSettingsObject] = Field(
        default=None,
        alias="kcpSettings",
        description="mKCP transport settings"
    )
    
    ws_settings: Optional[WebSocketSettingsObject] = Field(
        default=None,
        alias="wsSettings",
        description="WebSocket transport settings"
    )
    
    http_settings: Optional[HttpSettingsObject] = Field(
        default=None,
        alias="httpSettings",
        description="HTTP/2 transport settings"
    )
    
    grpc_settings: Optional[GrpcSettingsObject] = Field(
        default=None,
        alias="grpcSettings",
        description="gRPC transport settings"
    )
    
    quic_settings: Optional[QuicSettingsObject] = Field(
        default=None,
        alias="quicSettings",
        description="QUIC transport settings"
    )
    
    gun_settings: Optional[GunSettingsObject] = Field(
        default=None,
        alias="gunSettings",
        description="gRPC-Web transport settings"
    )
    
    httpupgrade_settings: Optional[HttpUpgradeSettingsObject] = Field(
        default=None,
        alias="httpupgradeSettings",
        description="HTTP Upgrade transport settings"
    )
    
    xhttp_settings: Optional[XhttpSettingsObject] = Field(
        default=None,
        alias="xhttpSettings",
        description="XHTTP transport settings"
    )
