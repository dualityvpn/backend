"""
Inbound proxy configuration models for XTLS.
"""

from typing import Optional, List, Dict, Any, Union
from pydantic import Field, field_validator
from .base import XTLSBaseModel, ProtocolType, SniffType, AllocationStrategy, Address, PortRange
from .stream import StreamSettingsObject


class SniffingObject(XTLSBaseModel):
    """Traffic sniffing configuration."""
    
    enabled: bool = Field(
        default=False,
        description="Whether to enable traffic sniffing"
    )
    
    dest_override: Optional[List[SniffType]] = Field(
        default=None,
        alias="destOverride",
        description="List of traffic types to sniff and override destination"
    )
    
    metadata_only: bool = Field(
        default=False,
        alias="metadataOnly",
        description="Use connection metadata only for sniffing"
    )
    
    domains_excluded: Optional[List[str]] = Field(
        default=None,
        alias="domainsExcluded",
        description="Domains to exclude from destination override"
    )
    
    route_only: bool = Field(
        default=False,
        alias="routeOnly",
        description="Use sniffed domain for routing only, keep original IP"
    )


class AllocateObject(XTLSBaseModel):
    """Port allocation configuration."""
    
    strategy: AllocationStrategy = Field(
        default=AllocationStrategy.ALWAYS,
        description="Port allocation strategy"
    )
    
    refresh: Optional[int] = Field(
        default=None,
        description="Refresh interval for random allocation in minutes"
    )
    
    concurrency: Optional[int] = Field(
        default=None,
        description="Number of ports for random allocation"
    )


class InboundObject(XTLSBaseModel):
    """
    Inbound proxy configuration object.
    
    Configures incoming connections and the protocols they use.
    """
    
    listen: Optional[Address] = Field(
        default=None,
        description="Listening address (IP or Unix socket path)"
    )
    
    port: Optional[PortRange] = Field(
        default=None,
        description="Listening port(s)"
    )
    
    protocol: ProtocolType = Field(
        description="Inbound protocol type"
    )
    
    settings: Optional[Dict[str, Any]] = Field(
        default=None,
        description="Protocol-specific configuration"
    )
    
    stream_settings: Optional[StreamSettingsObject] = Field(
        default=None,
        alias="streamSettings",
        description="Transport layer configuration"
    )
    
    tag: Optional[str] = Field(
        default=None,
        description="Unique identifier for this inbound"
    )
    
    sniffing: Optional[SniffingObject] = Field(
        default=None,
        description="Traffic sniffing configuration"
    )
    
    allocate: Optional[AllocateObject] = Field(
        default=None,
        description="Port allocation configuration"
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
    
    @field_validator('port')
    @classmethod
    def validate_port(cls, v):
        """Validate port number range."""
        if v is not None and isinstance(v, int):
            if v < 1 or v > 65535:
                raise ValueError(f"Port number must be between 1 and 65535, got {v}")
        return v
