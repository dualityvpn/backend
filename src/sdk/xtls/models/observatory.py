"""
Observatory configuration models for XTLS.
"""

from typing import Optional, List, Dict, Any
from pydantic import Field
from .base import XTLSBaseModel


class ObservatoryObject(XTLSBaseModel):
    """
    Observatory configuration object.
    
    Background connection observation to detect outbound proxy connection status.
    """
    
    subject_selector: Optional[List[str]] = Field(
        default=None,
        alias="subjectSelector",
        description="List of outbound tags to observe"
    )
    
    probe_url: Optional[str] = Field(
        default=None,
        alias="probeURL",
        description="URL to probe for connectivity testing"
    )
    
    probe_interval: Optional[str] = Field(
        default=None,
        alias="probeInterval",
        description="Interval between probes (e.g., '1m', '30s')"
    )
    
    enable_concurrency: bool = Field(
        default=False,
        alias="enableConcurrency",
        description="Enable concurrent probing"
    )


class BurstObservatoryObject(XTLSBaseModel):
    """
    Burst Observatory configuration object.
    
    Concurrent connection observation to detect outbound proxy connection status.
    """
    
    subject_selector: Optional[List[str]] = Field(
        default=None,
        alias="subjectSelector",
        description="List of outbound tags to observe"
    )
    
    ping_config: Optional[Dict[str, Any]] = Field(
        default=None,
        alias="pingConfig",
        description="Ping configuration for burst testing"
    )
