"""
XTLS Configuration Management Module

A comprehensive Python module for managing XTLS (Xray-Core) configurations
using Pydantic models. Supports both client and server configurations.

Features:
- Fully typed Pydantic models for all XTLS configuration objects
- Client and server configuration templates
- Configuration validation and merging utilities
- JSON import/export with proper field aliasing
- Type-safe configuration management

Usage:
    from sdk.xtls import XTLSConfig, XTLSConfigManager
    
    # Create a configuration manager
    manager = XTLSConfigManager()
    
    # Create client template
    client_config = manager.create_client_template(
        local_port=1080,
        server_address="example.com",
        server_port=443,
        protocol="vless"
    )
    
    # Save configuration
    manager.save_to_file(client_config, "client.json")
    
    # Load and validate configuration
    config = manager.load_from_file("client.json")
    validation = manager.validate_config(config)
"""

from .models import *
from .models.base import *
from .config_manager import XTLSConfigManager

__version__ = "1.0.0"
__all__ = [
    # Main configuration model
    "XTLSConfig",
    
    # Configuration objects
    "LogObject",
    "ApiObject",
    "DnsObject", 
    "RoutingObject",
    "PolicyObject",
    "InboundObject",
    "OutboundObject",
    "TransportObject",
    "StatsObject",
    "ReverseObject",
    "FakeDnsObject",
    "MetricsObject",
    "ObservatoryObject",
    "BurstObservatoryObject",
    
    # Utilities
    "XTLSConfigManager",
    
    # Base classes and enums
    "XTLSBaseModel",
    "LogLevel",
    "MaskLevel",
    "ProtocolType",
    "NetworkType",
    "DomainStrategy",
    "SniffType",
    "AllocationStrategy",
]