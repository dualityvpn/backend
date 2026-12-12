"""
Routing configuration models for XTLS.
"""

from typing import Optional, List, Dict, Any, Union
from pydantic import Field
from .base import XTLSBaseModel, DomainStrategy, NetworkType


class RoutingRuleObject(XTLSBaseModel):
    """Individual routing rule configuration."""
    
    domain_matcher: Optional[str] = Field(
        default=None,
        alias="domainMatcher",
        description="Domain matching algorithm"
    )
    
    type: Optional[str] = Field(
        default="field",
        description="Rule type (field)"
    )
    
    domain: Optional[List[str]] = Field(
        default=None,
        description="List of domains to match"
    )
    
    ip: Optional[List[str]] = Field(
        default=None,
        description="List of IP addresses/ranges to match"
    )
    
    port: Optional[Union[str, int]] = Field(
        default=None,
        description="Port number or range to match"
    )
    
    source_port: Optional[Union[str, int]] = Field(
        default=None,
        alias="sourcePort",
        description="Source port to match"
    )
    
    network: Optional[NetworkType] = Field(
        default=None,
        description="Network type to match"
    )
    
    source: Optional[List[str]] = Field(
        default=None,
        description="Source IP addresses to match"
    )
    
    user: Optional[List[str]] = Field(
        default=None,
        description="User emails to match"
    )
    
    inbound_tag: Optional[List[str]] = Field(
        default=None,
        alias="inboundTag",
        description="Inbound tags to match"
    )
    
    protocol: Optional[List[str]] = Field(
        default=None,
        description="Protocols to match"
    )
    
    attrs: Optional[str] = Field(
        default=None,
        description="Connection attributes"
    )
    
    outbound_tag: Optional[str] = Field(
        default=None,
        alias="outboundTag",
        description="Target outbound tag"
    )
    
    balancer_tag: Optional[str] = Field(
        default=None,
        alias="balancerTag",
        description="Load balancer tag"
    )


class BalancerObject(XTLSBaseModel):
    """Load balancer configuration."""
    
    tag: str = Field(
        description="Balancer identifier"
    )
    
    selector: Optional[List[str]] = Field(
        default=None,
        description="List of outbound tags to balance between"
    )
    
    strategy: Optional[Dict[str, Any]] = Field(
        default=None,
        description="Balancing strategy configuration"
    )
    
    fallback_tag: Optional[str] = Field(
        default=None,
        alias="fallbackTag",
        description="Fallback outbound when all selectors fail"
    )


class RoutingObject(XTLSBaseModel):
    """
    Routing configuration object.
    
    Configures routing rules to route connections through different outbounds.
    """
    
    domain_strategy: Optional[DomainStrategy] = Field(
        default=None,
        alias="domainStrategy",
        description="Domain resolution strategy for routing"
    )
    
    domain_matcher: Optional[str] = Field(
        default=None,
        alias="domainMatcher",
        description="Domain matching algorithm"
    )
    
    rules: Optional[List[RoutingRuleObject]] = Field(
        default=None,
        description="List of routing rules"
    )
    
    balancers: Optional[List[BalancerObject]] = Field(
        default=None,
        description="Load balancer configurations"
    )
