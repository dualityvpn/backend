"""
XTLS Configuration Models

Comprehensive Pydantic models for XTLS configuration management.
Supports both client and server configurations.
"""

from .base import *
from .config import XTLSConfig
from .log import LogObject
from .api import ApiObject
from .dns import DnsObject
from .routing import RoutingObject, RoutingRuleObject, BalancerObject
from .policy import PolicyObject
from .inbound import InboundObject, SniffingObject, AllocateObject
from .outbound import OutboundObject, ProxySettingsObject, MuxObject, TrojanServerObject, TrojanSettingsObject
from .transport import (
    TransportObject, 
    HeaderType,
    TcpHeaderObject,
    TcpSettingsObject, 
    KcpHeaderObject,
    KcpSettingsObject,
    WebSocketSettingsObject,
    HttpSettingsObject,
    GrpcSettingsObject,
    QuicSettingsObject,
    HttpUpgradeSettingsObject,
    XhttpSettingsObject,
    GunSettingsObject
)
from .security import (
    CertificateUsage,
    CertificateObject,
    TlsSettingsObject,
    TlsFingerprint,
    XtlsSettingsObject,
    XtlsFlow,
    RealitySettingsObject,
    SecurityType
)
from .stream import StreamSettingsObject
from .stats import StatsObject
from .reverse import ReverseObject
from .fakedns import FakeDnsObject
from .metrics import MetricsObject
from .observatory import ObservatoryObject, BurstObservatoryObject

__all__ = [
    # Base classes and enums
    "XTLSBaseModel",
    "LogLevel",
    "MaskLevel", 
    "ProtocolType",
    "NetworkType",
    "TransportType",
    "DomainStrategy",
    "SniffType",
    "AllocationStrategy",
    "Address",
    "PortRange",
    
    # Main config
    "XTLSConfig",
    
    # Config objects
    "LogObject",
    "ApiObject", 
    "DnsObject",
    "RoutingObject",
    "RoutingRuleObject",
    "BalancerObject",
    "PolicyObject",
    "InboundObject",
    "SniffingObject",
    "AllocateObject",
    "OutboundObject",
    "ProxySettingsObject",
    "MuxObject",
    "TrojanServerObject",
    "TrojanSettingsObject",
    "TransportObject",
    
    # Transport-specific objects
    "HeaderType",
    "TcpHeaderObject",
    "TcpSettingsObject",
    "KcpHeaderObject", 
    "KcpSettingsObject",
    "WebSocketSettingsObject",
    "HttpSettingsObject",
    "GrpcSettingsObject",
    "QuicSettingsObject",
    "HttpUpgradeSettingsObject",
    "XhttpSettingsObject",
    "GunSettingsObject",
    
    # Security objects
    "CertificateUsage",
    "CertificateObject", 
    "TlsSettingsObject",
    "TlsFingerprint",
    "XtlsSettingsObject",
    "XtlsFlow",
    "RealitySettingsObject",
    "SecurityType",
    
    # Stream settings
    "StreamSettingsObject",
    
    # Other config objects
    "StatsObject",
    "ReverseObject",
    "FakeDnsObject",
    "MetricsObject",
    "ObservatoryObject",
    "BurstObservatoryObject",
]
