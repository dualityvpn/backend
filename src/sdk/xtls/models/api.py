"""
API configuration models for XTLS.
"""

from typing import Optional, List
from pydantic import Field
from .base import XTLSBaseModel


class ApiObject(XTLSBaseModel):
    """
    API configuration object.
    
    Configures how XTLS provides API interfaces for remote calling.
    """
    
    tag: Optional[str] = Field(
        default=None,
        description="Tag for inbound connection used for API"
    )
    
    services: Optional[List[str]] = Field(
        default=None,
        description="List of enabled API services"
    )
    
    listen: Optional[str] = Field(
        default=None,
        description="API listening address"
    )
    
    enable_reflection: bool = Field(
        default=False,
        alias="enableReflection",
        description="Enable gRPC reflection"
    )
