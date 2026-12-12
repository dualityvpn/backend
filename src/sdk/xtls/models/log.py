"""
Log configuration models for XTLS.
"""

from typing import Optional
from pydantic import Field
from .base import XTLSBaseModel, LogLevel, MaskLevel


class LogObject(XTLSBaseModel):
    """
    Log configuration object.
    
    Controls how XTLS emits logs including access logs and error logs.
    """
    
    access: Optional[str] = Field(
        default=None,
        description="File path for access log. Use 'none' to disable access logs."
    )
    
    error: Optional[str] = Field(
        default=None,
        description="File path for error log. Use 'none' to disable error logs."
    )
    
    loglevel: LogLevel = Field(
        default=LogLevel.WARNING,
        description="Log level for error logs"
    )
    
    dns_log: bool = Field(
        default=False,
        alias="dnsLog",
        description="Log DNS queries made by built-in DNS clients"
    )
    
    mask_address: Optional[MaskLevel] = Field(
        default=None,
        alias="maskAddress",
        description="IP address masking level for privacy protection"
    )
