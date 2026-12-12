"""
Statistics configuration models for XTLS.
"""

from typing import Optional
from pydantic import Field
from .base import XTLSBaseModel


class StatsObject(XTLSBaseModel):
    """
    Statistics configuration object.
    
    Configures traffic statistics collection and reporting.
    """
    
    # XTLS stats configuration is typically minimal
    # Most configuration is handled through policy settings
    pass
