"""
Policy configuration models for XTLS.
"""

from typing import Optional, Dict, Any
from pydantic import Field
from .base import XTLSBaseModel


class PolicyLevelObject(XTLSBaseModel):
    """Policy configuration for a specific user level."""
    
    handshake: Optional[int] = Field(
        default=None,
        description="Handshake timeout in seconds"
    )
    
    conn_idle: Optional[int] = Field(
        default=None,
        alias="connIdle",
        description="Connection idle timeout in seconds"
    )
    
    uplink_only: Optional[int] = Field(
        default=None,
        alias="uplinkOnly",
        description="Uplink-only timeout in seconds"
    )
    
    downlink_only: Optional[int] = Field(
        default=None,
        alias="downlinkOnly",
        description="Downlink-only timeout in seconds"
    )
    
    stats_user_uplink: bool = Field(
        default=False,
        alias="statsUserUplink",
        description="Enable uplink statistics for user"
    )
    
    stats_user_downlink: bool = Field(
        default=False,
        alias="statsUserDownlink",
        description="Enable downlink statistics for user"
    )
    
    buffer_size: Optional[int] = Field(
        default=None,
        alias="bufferSize",
        description="Internal buffer size in bytes"
    )


class SystemPolicyObject(XTLSBaseModel):
    """System-level policy configuration."""
    
    stats_inbound_uplink: bool = Field(
        default=False,
        alias="statsInboundUplink",
        description="Enable uplink statistics for inbound"
    )
    
    stats_inbound_downlink: bool = Field(
        default=False,
        alias="statsInboundDownlink",
        description="Enable downlink statistics for inbound"
    )
    
    stats_outbound_uplink: bool = Field(
        default=False,
        alias="statsOutboundUplink",
        description="Enable uplink statistics for outbound"
    )
    
    stats_outbound_downlink: bool = Field(
        default=False,
        alias="statsOutboundDownlink",
        description="Enable downlink statistics for outbound"
    )


class PolicyObject(XTLSBaseModel):
    """
    Policy configuration object.
    
    Local policy configurations, specifying different user levels and corresponding policies.
    """
    
    levels: Optional[Dict[str, PolicyLevelObject]] = Field(
        default=None,
        description="Policy levels configuration"
    )
    
    system: Optional[SystemPolicyObject] = Field(
        default=None,
        description="System-level policy configuration"
    )
