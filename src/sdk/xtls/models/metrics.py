"""
Metrics configuration models for XTLS.
"""

from typing import Optional, List, Dict, Any
from pydantic import Field
from .base import XTLSBaseModel


class MetricsObject(XTLSBaseModel):
    """
    Metrics configuration object.
    
    A more straightforward way to export metrics compared to stats.
    """
    
    tag: Optional[str] = Field(
        default=None,
        description="Tag for metrics outbound"
    )
    
    # Metrics configuration is typically handled by the metrics system
    # Specific implementation details would depend on the metrics backend
