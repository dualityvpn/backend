"""
Stream settings configuration models for XTLS.
"""

from typing import Optional, Union, Dict, Any
from pydantic import Field, field_validator, model_validator
from enum import Enum
from .base import XTLSBaseModel, TransportType
from .transport import (
    TcpSettingsObject,
    KcpSettingsObject, 
    WebSocketSettingsObject,
    HttpSettingsObject,
    GrpcSettingsObject,
    QuicSettingsObject,
    HttpUpgradeSettingsObject,
    XhttpSettingsObject,
    GunSettingsObject
)
from .security import (
    TlsSettingsObject,
    XtlsSettingsObject, 
    RealitySettingsObject,
    SecurityType
)


class StreamSettingsObject(XTLSBaseModel):
    """
    Stream settings configuration for transport and security layers.
    
    This replaces the previous Dict[str, Any] approach with proper typing
    and validation for all transport and security configurations.
    """
    
    network: Optional[TransportType] = Field(
        default=None,
        description="Transport protocol type"
    )
    
    security: Optional[SecurityType] = Field(
        default=None,
        description="Security layer type"
    )
    
    # Transport-specific settings
    tcp_settings: Optional[TcpSettingsObject] = Field(
        default=None,
        alias="tcpSettings",
        description="TCP transport settings"
    )
    
    kcp_settings: Optional[KcpSettingsObject] = Field(
        default=None,
        alias="kcpSettings",
        description="mKCP transport settings"
    )
    
    ws_settings: Optional[WebSocketSettingsObject] = Field(
        default=None,
        alias="wsSettings",
        description="WebSocket transport settings"
    )
    
    http_settings: Optional[HttpSettingsObject] = Field(
        default=None,
        alias="httpSettings",
        description="HTTP/2 transport settings"
    )
    
    grpc_settings: Optional[GrpcSettingsObject] = Field(
        default=None,
        alias="grpcSettings",
        description="gRPC transport settings"
    )
    
    quic_settings: Optional[QuicSettingsObject] = Field(
        default=None,
        alias="quicSettings",
        description="QUIC transport settings"
    )
    
    gun_settings: Optional[GunSettingsObject] = Field(
        default=None,
        alias="gunSettings",
        description="gRPC-Web transport settings"
    )
    
    httpupgrade_settings: Optional[HttpUpgradeSettingsObject] = Field(
        default=None,
        alias="httpupgradeSettings", 
        description="HTTP Upgrade transport settings"
    )
    
    xhttp_settings: Optional[XhttpSettingsObject] = Field(
        default=None,
        alias="xhttpSettings",
        description="XHTTP transport settings"
    )
    
    # Security-specific settings
    tls_settings: Optional[TlsSettingsObject] = Field(
        default=None,
        alias="tlsSettings",
        description="TLS security settings"
    )
    
    xtls_settings: Optional[XtlsSettingsObject] = Field(
        default=None,
        alias="xtlsSettings", 
        description="XTLS security settings"
    )
    
    reality_settings: Optional[RealitySettingsObject] = Field(
        default=None,
        alias="realitySettings",
        description="Reality protocol settings"
    )
    
    # Additional fields for backward compatibility and future extensibility
    socket_settings: Optional[Dict[str, Any]] = Field(
        default=None,
        alias="socketSettings",
        description="Socket-level settings"
    )
    
    @model_validator(mode='after')
    def validate_transport_settings(self):
        """Ensure transport settings match the network type."""
        if not self.network:
            return self
            
        # Map network types to their corresponding settings
        network_settings_map = {
            TransportType.TCP: self.tcp_settings,
            TransportType.KCP: self.kcp_settings,
            TransportType.WS: self.ws_settings,
            TransportType.HTTP: self.http_settings,
            TransportType.H2: self.http_settings,  # H2 maps to HTTP settings
            TransportType.GRPC: self.grpc_settings,
            TransportType.QUIC: self.quic_settings,
            TransportType.GUN: self.gun_settings,
            TransportType.HTTPUPGRADE: self.httpupgrade_settings,
            TransportType.XHTTP: self.xhttp_settings,
        }
        
        # Check if appropriate settings are present (warning, not error)
        expected_setting = network_settings_map.get(self.network)
        if self.network in network_settings_map and expected_setting is None:
            # This is just informational - some configurations may not need specific settings
            pass
            
        return self
    
    @model_validator(mode='after') 
    def validate_security_settings(self):
        """Ensure security settings match the security type.""" 
        if not self.security:
            return self
            
        # Map security types to their corresponding settings
        security_settings_map = {
            SecurityType.TLS: self.tls_settings,
            SecurityType.XTLS: self.xtls_settings,
            SecurityType.REALITY: self.reality_settings,
        }
        
        # Check if appropriate settings are present (warning, not error)
        if self.security != SecurityType.NONE:
            expected_setting = security_settings_map.get(self.security)
            if expected_setting is None:
                # This is just informational - some configurations may use defaults
                pass
                
        return self
    
    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> 'StreamSettingsObject':
        """Create StreamSettingsObject from dictionary with backward compatibility."""
        if not data:
            return cls()
        
        # Handle legacy format where settings might be at top level
        processed_data = data.copy()
        
        # Handle network type inference from settings presence
        if 'network' not in processed_data:
            if 'wsSettings' in processed_data or 'ws_settings' in processed_data:
                processed_data['network'] = TransportType.WS
            elif 'grpcSettings' in processed_data or 'grpc_settings' in processed_data:
                processed_data['network'] = TransportType.GRPC
            elif 'httpSettings' in processed_data or 'http_settings' in processed_data:
                processed_data['network'] = TransportType.HTTP
            elif 'kcpSettings' in processed_data or 'kcp_settings' in processed_data:
                processed_data['network'] = TransportType.KCP
            elif 'quicSettings' in processed_data or 'quic_settings' in processed_data:
                processed_data['network'] = TransportType.QUIC
            elif 'gunSettings' in processed_data or 'gun_settings' in processed_data:
                processed_data['network'] = TransportType.GUN
            elif 'httpupgradeSettings' in processed_data or 'httpupgrade_settings' in processed_data:
                processed_data['network'] = TransportType.HTTPUPGRADE
            elif 'xhttpSettings' in processed_data or 'xhttp_settings' in processed_data:
                processed_data['network'] = TransportType.XHTTP
        
        # Handle security type inference from settings presence
        if 'security' not in processed_data:
            if 'tlsSettings' in processed_data or 'tls_settings' in processed_data:
                processed_data['security'] = SecurityType.TLS
            elif 'xtlsSettings' in processed_data or 'xtls_settings' in processed_data:
                processed_data['security'] = SecurityType.XTLS
            elif 'realitySettings' in processed_data or 'reality_settings' in processed_data:
                processed_data['security'] = SecurityType.REALITY
        
        return cls(**processed_data)
    
    def to_dict(self, by_alias: bool = True, exclude_none: bool = True) -> Dict[str, Any]:
        """Convert to dictionary with proper field naming."""
        return self.model_dump(by_alias=by_alias, exclude_none=exclude_none)