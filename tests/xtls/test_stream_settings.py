"""
Tests for StreamSettingsObject and security models.
"""

import pytest

from sdk.xtls.models.stream import StreamSettingsObject
from sdk.xtls.models.base import TransportType
from sdk.xtls.models.security import (
    TlsSettingsObject, XtlsSettingsObject, RealitySettingsObject,
    SecurityType, CertificateObject
)
from sdk.xtls.models.transport import (
    WebSocketSettingsObject, GrpcSettingsObject
)
from sdk.xtls.models.inbound import InboundObject
from sdk.xtls.models.outbound import OutboundObject
from sdk.xtls import ProtocolType


@pytest.mark.unit
@pytest.mark.stream_settings
class TestStreamSettingsObject:
    """Test StreamSettingsObject functionality."""
    
    def test_empty_stream_settings(self):
        """Test empty stream settings creation."""
        stream = StreamSettingsObject()
        
        assert stream.network is None
        assert stream.security is None
        assert stream.tcp_settings is None
        assert stream.ws_settings is None
        assert stream.tls_settings is None
    
    def test_websocket_with_tls(self):
        """Test WebSocket with TLS configuration."""
        stream = StreamSettingsObject(
            network=TransportType.WS,
            security=SecurityType.TLS,
            ws_settings=WebSocketSettingsObject(
                path="/websocket",
                host="example.com"
            ),
            tls_settings=TlsSettingsObject(
                server_name="example.com",
                allow_insecure=False
            )
        )
        
        assert stream.network == TransportType.WS
        assert stream.security == SecurityType.TLS
        assert stream.ws_settings.path == "/websocket"
        assert stream.tls_settings.server_name == "example.com"
    
    def test_grpc_with_xtls(self):
        """Test gRPC with XTLS configuration."""
        stream = StreamSettingsObject(
            network=TransportType.GRPC,
            security=SecurityType.XTLS,
            grpc_settings=GrpcSettingsObject(
                service_name="TunService",
                idle_timeout=60
            ),
            xtls_settings=XtlsSettingsObject(
                server_name="example.com",
                allow_insecure=False
            )
        )
        
        assert stream.network == TransportType.GRPC
        assert stream.security == SecurityType.XTLS
        assert stream.grpc_settings.service_name == "TunService"
        assert stream.xtls_settings.server_name == "example.com"
    
    def test_reality_protocol(self):
        """Test Reality protocol configuration."""
        stream = StreamSettingsObject(
            network=TransportType.TCP,
            security=SecurityType.REALITY,
            reality_settings=RealitySettingsObject(
                dest="example.com:443",
                server_names=["example.com"],
                private_key="test_key",
                short_ids=["abc123"]
            )
        )
        
        assert stream.network == TransportType.TCP
        assert stream.security == SecurityType.REALITY
        assert stream.reality_settings.dest == "example.com:443"
        assert "example.com" in stream.reality_settings.server_names
    
    def test_from_dict_conversion(self):
        """Test creating StreamSettingsObject from dictionary."""
        data = {
            "network": "ws",
            "security": "tls",
            "wsSettings": {
                "path": "/websocket",
                "host": "example.com"
            },
            "tlsSettings": {
                "serverName": "example.com",
                "allowInsecure": False
            }
        }
        
        stream = StreamSettingsObject.from_dict(data)
        
        assert stream.network == TransportType.WS
        assert stream.security == SecurityType.TLS
        assert stream.ws_settings.path == "/websocket"
        assert stream.tls_settings.server_name == "example.com"
    
    def test_network_inference(self):
        """Test automatic network type inference from settings."""
        data = {
            "wsSettings": {
                "path": "/websocket"
            }
        }
        
        stream = StreamSettingsObject.from_dict(data)
        
        assert stream.network == TransportType.WS
        assert stream.ws_settings.path == "/websocket"
    
    def test_security_inference(self):
        """Test automatic security type inference from settings."""
        data = {
            "tlsSettings": {
                "serverName": "example.com"
            }
        }
        
        stream = StreamSettingsObject.from_dict(data)
        
        assert stream.security == SecurityType.TLS
        assert stream.tls_settings.server_name == "example.com"
    
    def test_serialization_with_aliases(self):
        """Test proper serialization with field aliases."""
        stream = StreamSettingsObject(
            network=TransportType.GRPC,
            security=SecurityType.TLS,
            grpc_settings=GrpcSettingsObject(service_name="TestService"),
            tls_settings=TlsSettingsObject(server_name="test.com")
        )
        
        data = stream.to_dict(by_alias=True, exclude_none=True)
        
        expected_keys = {"network", "security", "grpcSettings", "tlsSettings"}
        assert expected_keys.issubset(set(data.keys()))
        assert data["grpcSettings"]["serviceName"] == "TestService"
        assert data["tlsSettings"]["serverName"] == "test.com"


class TestSecurityModels:
    """Test security-specific models."""
    
    def test_tls_settings_basic(self):
        """Test basic TLS settings."""
        tls = TlsSettingsObject(
            server_name="example.com",
            allow_insecure=False,
            alpn=["http/1.1", "h2"]
        )
        
        assert tls.server_name == "example.com"
        assert tls.allow_insecure is False
        assert "h2" in tls.alpn
    
    def test_tls_with_certificates(self):
        """Test TLS with certificate configuration."""
        cert = CertificateObject(
            certificate_file="/path/to/cert.pem",
            key_file="/path/to/key.pem"
        )
        
        tls = TlsSettingsObject(
            server_name="example.com",
            certificates=[cert]
        )
        
        assert len(tls.certificates) == 1
        assert tls.certificates[0].certificate_file == "/path/to/cert.pem"
    
    def test_xtls_settings(self):
        """Test XTLS settings."""
        xtls = XtlsSettingsObject(
            server_name="example.com",
            allow_insecure=False
        )
        
        assert xtls.server_name == "example.com"
        assert xtls.allow_insecure is False
    
    def test_reality_settings(self):
        """Test Reality protocol settings."""
        reality = RealitySettingsObject(
            dest="real-site.com:443",
            server_names=["masked-site.com"],
            private_key="test_private_key",
            short_ids=["a1b2", "c3d4"]
        )
        
        assert reality.dest == "real-site.com:443"
        assert "masked-site.com" in reality.server_names
        assert len(reality.short_ids) == 2


class TestInboundOutboundIntegration:
    """Test integration with InboundObject and OutboundObject."""
    
    def test_inbound_with_stream_settings(self):
        """Test InboundObject with StreamSettingsObject."""
        stream = StreamSettingsObject(
            network=TransportType.WS,
            security=SecurityType.TLS,
            ws_settings=WebSocketSettingsObject(path="/websocket"),
            tls_settings=TlsSettingsObject(server_name="example.com")
        )
        
        inbound = InboundObject(
            listen="127.0.0.1",
            port=443,
            protocol=ProtocolType.VLESS,
            stream_settings=stream
        )
        
        assert inbound.stream_settings.network == TransportType.WS
        assert inbound.stream_settings.security == SecurityType.TLS
        assert inbound.stream_settings.ws_settings.path == "/websocket"
    
    def test_outbound_with_stream_settings(self):
        """Test OutboundObject with StreamSettingsObject."""
        stream = StreamSettingsObject(
            network=TransportType.GRPC,
            security=SecurityType.XTLS,
            grpc_settings=GrpcSettingsObject(service_name="TunService"),
            xtls_settings=XtlsSettingsObject(server_name="example.com")
        )
        
        outbound = OutboundObject(
            protocol=ProtocolType.VLESS,
            stream_settings=stream
        )
        
        assert outbound.stream_settings.network == TransportType.GRPC
        assert outbound.stream_settings.security == SecurityType.XTLS
        assert outbound.stream_settings.grpc_settings.service_name == "TunService"
    
    def test_backward_compatibility_dict(self):
        """Test backward compatibility with dict-style stream settings."""
        # This should still work for legacy configurations
        inbound_data = {
            "listen": "127.0.0.1",
            "port": 443,
            "protocol": "vless",
            "streamSettings": {
                "network": "ws",
                "security": "tls",
                "wsSettings": {
                    "path": "/websocket"
                },
                "tlsSettings": {
                    "serverName": "example.com"
                }
            }
        }
        
        inbound = InboundObject(**inbound_data)
        
        # Should automatically convert to StreamSettingsObject
        assert isinstance(inbound.stream_settings, StreamSettingsObject)
        assert inbound.stream_settings.network == TransportType.WS
        assert inbound.stream_settings.security == SecurityType.TLS


class TestRealWorldExamples:
    """Test with real-world configuration examples."""
    
    def test_vless_grpc_tls_config(self):
        """Test VLESS + gRPC + TLS configuration."""
        config_data = {
            "network": "grpc",
            "security": "tls",
            "grpcSettings": {
                "serviceName": "TunService",
                "multiMode": False,
                "idle_timeout": 60,
                "health_check_timeout": 20
            },
            "tlsSettings": {
                "serverName": "example.com",
                "allowInsecure": False,
                "alpn": ["h2", "http/1.1"]
            }
        }
        
        stream = StreamSettingsObject.from_dict(config_data)
        
        assert stream.network == TransportType.GRPC
        assert stream.security == SecurityType.TLS
        assert stream.grpc_settings.service_name == "TunService"
        assert stream.grpc_settings.idle_timeout == 60
        assert stream.tls_settings.server_name == "example.com"
        assert "h2" in stream.tls_settings.alpn
    
    def test_vmess_ws_tls_config(self):
        """Test VMess + WebSocket + TLS configuration."""
        config_data = {
            "network": "ws",
            "security": "tls", 
            "wsSettings": {
                "path": "/vmess?ed=2048",
                "host": "cdn.example.com",
                "headers": {
                    "User-Agent": "Mozilla/5.0"
                }
            },
            "tlsSettings": {
                "serverName": "cdn.example.com",
                "allowInsecure": False
            }
        }
        
        stream = StreamSettingsObject.from_dict(config_data)
        
        assert stream.network == TransportType.WS
        assert stream.security == SecurityType.TLS
        assert "ed=2048" in stream.ws_settings.path
        assert stream.ws_settings.host == "cdn.example.com"
        assert stream.tls_settings.server_name == "cdn.example.com"
    
    def test_trojan_tcp_reality_config(self):
        """Test Trojan + TCP + Reality configuration."""
        config_data = {
            "network": "tcp",
            "security": "reality",
            "realitySettings": {
                "dest": "www.microsoft.com:443",
                "serverNames": ["www.microsoft.com"],
                "privateKey": "example_private_key",
                "shortIds": ["a1b2c3d4"]
            }
        }
        
        stream = StreamSettingsObject.from_dict(config_data)
        
        assert stream.network == TransportType.TCP
        assert stream.security == SecurityType.REALITY
        assert stream.reality_settings.dest == "www.microsoft.com:443"
        assert "www.microsoft.com" in stream.reality_settings.server_names