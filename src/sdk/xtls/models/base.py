"""
Common base classes and types for XTLS configuration.
"""

from typing import Any, Dict, Optional, Union, List
from pydantic import BaseModel, Field, ConfigDict, model_serializer
from enum import Enum


class XTLSBaseModel(BaseModel):
    """Base class for all XTLS configuration models."""
    
    model_config = ConfigDict(
        extra="allow",  # Allow extra fields for extensibility
        use_enum_values=True,
        validate_assignment=True,
        populate_by_name=True  # Allow using both field names and aliases
    )

    @model_serializer(mode='wrap')
    def _exclude_none(self, handler):
        data = handler(self)
        return {k: v for k, v in data.items() if v is not None}


class LogLevel(str, Enum):
    """Log levels for XTLS."""
    DEBUG = "debug"
    INFO = "info"
    WARNING = "warning"
    ERROR = "error"
    NONE = "none"


class MaskLevel(str, Enum):
    """IP address masking levels."""
    QUARTER = "quarter"
    HALF = "half"
    FULL = "full"


class ProtocolType(str, Enum):
    """Supported protocol types."""
    # Inbound protocols
    DOKODEMO_DOOR = "dokodemo-door"
    HTTP = "http"
    SHADOWSOCKS = "shadowsocks"
    SOCKS = "socks"
    VLESS = "vless"
    VMESS = "vmess"
    TROJAN = "trojan"
    WIREGUARD = "wireguard"
    
    # Outbound protocols
    BLACKHOLE = "blackhole"
    DNS = "dns"
    FREEDOM = "freedom"
    LOOPBACK = "loopback"


class NetworkType(str, Enum):
    """Network types for routing (protocol level)."""
    TCP = "tcp"
    UDP = "udp"
    TCP_UDP = "tcp,udp"


class TransportType(str, Enum):
    """Transport layer types for stream settings based on Xray-core documentation."""
    # Official transport types from Xray-core docs
    RAW = "raw"  # Previously called "tcp", renamed in v24.9.30+
    TCP = "tcp"  # Alias for raw for backward compatibility
    XHTTP = "xhttp"
    KCP = "kcp"
    GRPC = "grpc"
    WS = "ws"
    HTTPUPGRADE = "httpupgrade"
    
    # Legacy/additional types that may be found in configs
    HTTP = "http"  # Sometimes used for HTTP/2
    H2 = "h2"     # HTTP/2 alias
    QUIC = "quic" # May be deprecated but still in some configs
    GUN = "gun"   # gRPC tunnel, sometimes used
    XRAY = "xray" # Some configs use this


class DomainStrategy(str, Enum):
    """Domain resolution strategies."""
    AS_IS = "AsIs"
    USE_IP = "UseIP"
    USE_IPV4 = "UseIPv4" 
    USE_IPV6 = "UseIPv6"
    IP_IF_NON_MATCH = "IPIfNonMatch"
    IP_ON_DEMAND = "IPOnDemand"


class SniffType(str, Enum):
    """Traffic sniffing types."""
    HTTP = "http"
    TLS = "tls"
    QUIC = "quic"
    FAKEDNS = "fakedns"
    FAKEDNS_OTHERS = "fakedns+others"


class AllocationStrategy(str, Enum):
    """Port allocation strategies."""
    ALWAYS = "always"
    RANDOM = "random"


Address = Union[str, int]
PortRange = Union[int, str]
