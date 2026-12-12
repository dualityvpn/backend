"""
Reverse proxy configuration models for XTLS.
"""

from typing import Optional, List, Dict, Any
from pydantic import Field
from .base import XTLSBaseModel


class BridgeObject(XTLSBaseModel):
    """Bridge configuration for reverse proxy."""
    
    tag: str = Field(
        description="Bridge identifier"
    )
    
    domain: str = Field(
        description="Domain for the bridge"
    )


class PortalObject(XTLSBaseModel):
    """Portal configuration for reverse proxy."""
    
    tag: str = Field(
        description="Portal identifier"
    )
    
    domain: str = Field(
        description="Domain for the portal"
    )


class ReverseObject(XTLSBaseModel):
    """
    Reverse proxy configuration object.
    
    Configures the built-in reverse proxy to forward server traffic to client.
    """
    
    bridges: Optional[List[BridgeObject]] = Field(
        default=None,
        description="Bridge configurations"
    )
    
    portals: Optional[List[PortalObject]] = Field(
        default=None,
        description="Portal configurations"
    )
