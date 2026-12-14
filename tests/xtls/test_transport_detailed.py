"""
Detailed tests for WebSocket and gRPC transport models.
"""

import pytest
from pydantic import ValidationError

from sdk.xtls.models.transport import (
    WebSocketSettingsObject,
    GrpcSettingsObject,
    TransportObject
)


@pytest.mark.unit
@pytest.mark.transport_detailed
class TestWebSocketSettings:
    """Test WebSocket transport settings."""
    
    def test_websocket_defaults(self):
        """Test WebSocket with default values."""
        ws = WebSocketSettingsObject()
        
        assert ws.accept_proxy_protocol is False
        assert ws.path == "/"
        assert ws.host == ""
        assert ws.headers is None
    
    def test_websocket_full_config(self):
        """Test WebSocket with full configuration."""
        config = {
            "acceptProxyProtocol": True,
            "path": "/ws?ed=2560",
            "host": "example.com",
            "headers": {
                "User-Agent": "Mozilla/5.0",
                "X-Custom": "value"
            }
        }
        
        ws = WebSocketSettingsObject(**config)
        
        assert ws.accept_proxy_protocol is True
        assert ws.path == "/ws?ed=2560"
        assert ws.host == "example.com"
        assert ws.headers == {
            "User-Agent": "Mozilla/5.0",
            "X-Custom": "value"
        }
    
    def test_websocket_early_data_path(self):
        """Test WebSocket with early data configuration."""
        ws = WebSocketSettingsObject(path="/websocket?ed=1024")
        assert ws.path == "/websocket?ed=1024"
    
    def test_websocket_custom_headers(self):
        """Test WebSocket with custom headers."""
        headers = {
            "Authorization": "Bearer token123",
            "X-Real-IP": "192.168.1.1"
        }
        ws = WebSocketSettingsObject(headers=headers)
        assert ws.headers == headers
    
    def test_websocket_serialization(self):
        """Test WebSocket serialization with aliases."""
        ws = WebSocketSettingsObject(
            accept_proxy_protocol=True,
            path="/test",
            host="test.com"
        )
        
        data = ws.model_dump(by_alias=True)
        expected = {
            "acceptProxyProtocol": True,
            "path": "/test",
            "host": "test.com",
        }
        assert data == expected


@pytest.mark.unit
@pytest.mark.transport_detailed
class TestGrpcSettings:
    """Test gRPC transport settings."""
    
    def test_grpc_defaults(self):
        """Test gRPC with default values."""
        grpc = GrpcSettingsObject()
        
        assert grpc.service_name == ""
        assert grpc.multi_mode is False
        assert grpc.idle_timeout is None
        assert grpc.health_check_timeout == 20
        assert grpc.permit_without_stream is False
        assert grpc.initial_windows_size == 0
    
    def test_grpc_full_config(self):
        """Test gRPC with full configuration."""
        config = {
            "serviceName": "TunService",
            "multiMode": True,
            "idle_timeout": 60,
            "health_check_timeout": 30,
            "permit_without_stream": True,
            "initial_windows_size": 65536
        }
        
        grpc = GrpcSettingsObject(**config)
        
        assert grpc.service_name == "TunService"
        assert grpc.multi_mode is True
        assert grpc.idle_timeout == 60
        assert grpc.health_check_timeout == 30
        assert grpc.permit_without_stream is True
        assert grpc.initial_windows_size == 65536
    
    def test_grpc_idle_timeout_validation(self):
        """Test gRPC idle timeout validation."""
        # Valid timeout
        grpc = GrpcSettingsObject(idle_timeout=60)
        assert grpc.idle_timeout == 60
        
        # Minimum value enforcement
        with pytest.raises(ValidationError) as exc_info:
            GrpcSettingsObject(idle_timeout=5)
        assert "Input should be greater than or equal to 10" in str(exc_info.value)
    
    def test_grpc_cloudflare_config(self):
        """Test gRPC configuration for Cloudflare CDN."""
        # Configuration to prevent Cloudflare GOAWAY frames
        grpc = GrpcSettingsObject(
            service_name="TunService",
            initial_windows_size=35536,  # Disable dynamic window
            idle_timeout=60
        )
        
        assert grpc.initial_windows_size == 35536
        assert grpc.idle_timeout == 60
    
    def test_grpc_serialization(self):
        """Test gRPC serialization with aliases."""
        grpc = GrpcSettingsObject(
            service_name="TestService",
            multi_mode=True,
            idle_timeout=60
        )
        
        data = grpc.model_dump(by_alias=True)
        expected = {
            "serviceName": "TestService",
            "multiMode": True,
            "idle_timeout": 60,
            "health_check_timeout": 20,
            "permit_without_stream": False,
            "initial_windows_size": 0
        }
        assert data == expected
    
    def test_grpc_health_check_config(self):
        """Test gRPC health check configuration."""
        grpc = GrpcSettingsObject(
            idle_timeout=60,
            health_check_timeout=25,
            permit_without_stream=True
        )
        
        assert grpc.idle_timeout == 60
        assert grpc.health_check_timeout == 25
        assert grpc.permit_without_stream is True


@pytest.mark.unit
@pytest.mark.transport_detailed
class TestTransportObjectIntegration:
    """Test TransportObject with WebSocket and gRPC settings."""
    
    def test_transport_with_websocket(self):
        """Test TransportObject with WebSocket settings."""
        config = {
            "wsSettings": {
                "path": "/websocket",
                "host": "example.com",
                "acceptProxyProtocol": False
            }
        }
        
        transport = TransportObject(**config)
        
        assert transport.ws_settings is not None
        assert transport.ws_settings.path == "/websocket"
        assert transport.ws_settings.host == "example.com"
        assert transport.ws_settings.accept_proxy_protocol is False
    
    def test_transport_with_grpc(self):
        """Test TransportObject with gRPC settings."""
        config = {
            "grpcSettings": {
                "serviceName": "TunService",
                "multiMode": True,
                "idle_timeout": 60
            }
        }
        
        transport = TransportObject(**config)
        
        assert transport.grpc_settings is not None
        assert transport.grpc_settings.service_name == "TunService"
        assert transport.grpc_settings.multi_mode is True
        assert transport.grpc_settings.idle_timeout == 60
    
    def test_transport_with_both(self):
        """Test TransportObject with both WebSocket and gRPC settings."""
        config = {
            "wsSettings": {
                "path": "/websocket",
                "host": "ws.example.com"
            },
            "grpcSettings": {
                "serviceName": "TunService",
                "idle_timeout": 60
            }
        }
        
        transport = TransportObject(**config)
        
        # WebSocket settings
        assert transport.ws_settings is not None
        assert transport.ws_settings.path == "/websocket"
        assert transport.ws_settings.host == "ws.example.com"
        
        # gRPC settings
        assert transport.grpc_settings is not None
        assert transport.grpc_settings.service_name == "TunService"
        assert transport.grpc_settings.idle_timeout == 60
    
    def test_transport_serialization_full(self):
        """Test full TransportObject serialization."""
        transport = TransportObject(
            ws_settings=WebSocketSettingsObject(
                path="/websocket",
                host="ws.example.com",
                accept_proxy_protocol=True
            ),
            grpc_settings=GrpcSettingsObject(
                service_name="TunService",
                multi_mode=True,
                idle_timeout=60
            )
        )
        
        data = transport.model_dump(by_alias=True, exclude_none=True)
        
        expected = {
            "wsSettings": {
                "acceptProxyProtocol": True,
                "path": "/websocket",
                "host": "ws.example.com"
            },
            "grpcSettings": {
                "serviceName": "TunService",
                "multiMode": True,
                "idle_timeout": 60,
                "health_check_timeout": 20,
                "permit_without_stream": False,
                "initial_windows_size": 0
            }
        }
        
        assert data == expected


@pytest.mark.unit
@pytest.mark.transport_detailed
class TestRealWorldConfigs:
    """Test with real-world configuration examples."""
    
    def test_websocket_nginx_proxy(self):
        """Test WebSocket configuration for NGINX proxy."""
        config = {
            "acceptProxyProtocol": True,
            "path": "/websocket?ed=2048",
            "host": "www.example.com",
            "headers": {
                "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"
            }
        }
        
        ws = WebSocketSettingsObject(**config)
        
        assert ws.accept_proxy_protocol is True
        assert "ed=2048" in ws.path
        assert ws.host == "www.example.com"
        assert "Mozilla/5.0" in ws.headers["User-Agent"]
    
    def test_grpc_production_config(self):
        """Test gRPC configuration for production use."""
        config = {
            "serviceName": "TunService",
            "multiMode": False,  # Disabled for stability
            "idle_timeout": 300,  # 5 minutes
            "health_check_timeout": 20,
            "permit_without_stream": False,
            "initial_windows_size": 0  # Default dynamic window
        }
        
        grpc = GrpcSettingsObject(**config)
        
        assert grpc.service_name == "TunService"
        assert grpc.multi_mode is False
        assert grpc.idle_timeout == 300
        assert grpc.health_check_timeout == 20
        assert grpc.permit_without_stream is False
        assert grpc.initial_windows_size == 0
    
    def test_grpc_cloudflare_optimized(self):
        """Test gRPC configuration optimized for Cloudflare."""
        config = {
            "serviceName": "MyTunService",
            "multiMode": False,
            "idle_timeout": 60,
            "health_check_timeout": 20,
            "permit_without_stream": False,
            "initial_windows_size": 40960  # > 65535 to disable dynamic window
        }
        
        grpc = GrpcSettingsObject(**config)
        
        assert grpc.initial_windows_size == 40960
        assert grpc.idle_timeout == 60
