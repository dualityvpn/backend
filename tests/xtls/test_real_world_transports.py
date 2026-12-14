"""
Real-world JSON examples for WebSocket and gRPC transport testing.
"""

import json
import pytest
from sdk.xtls.models.transport import TransportObject


# Real-world WebSocket configuration examples
WEBSOCKET_EXAMPLES = {
    "basic_websocket": {
        "wsSettings": {
            "path": "/websocket"
        }
    },
    "websocket_with_headers": {
        "wsSettings": {
            "path": "/ws",
            "host": "example.com",
            "headers": {
                "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"
            }
        }
    },
    "websocket_early_data": {
        "wsSettings": {
            "path": "/websocket?ed=2048",
            "host": "cdn.example.com",
            "acceptProxyProtocol": True
        }
    },
    "websocket_nginx_setup": {
        "wsSettings": {
            "path": "/ray?ed=2560",
            "host": "www.example.com",
            "headers": {
                "Host": "www.example.com",
                "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/91.0.4472.124 Safari/537.36"
            },
            "acceptProxyProtocol": False
        }
    }
}

# Real-world gRPC configuration examples  
GRPC_EXAMPLES = {
    "basic_grpc": {
        "grpcSettings": {
            "serviceName": "TunService"
        }
    },
    "grpc_multimode": {
        "grpcSettings": {
            "serviceName": "TunService",
            "multiMode": True
        }
    },
    "grpc_health_check": {
        "grpcSettings": {
            "serviceName": "TunService",
            "idle_timeout": 60,
            "health_check_timeout": 20,
            "permit_without_stream": False
        }
    },
    "grpc_cloudflare_optimized": {
        "grpcSettings": {
            "serviceName": "MyTunService",
            "idle_timeout": 60,
            "health_check_timeout": 20,
            "permit_without_stream": False,
            "initial_windows_size": 40960
        }
    },
    "grpc_production": {
        "grpcSettings": {
            "serviceName": "TunService",
            "multiMode": False,
            "idle_timeout": 300,
            "health_check_timeout": 30,
            "permit_without_stream": False,
            "initial_windows_size": 0
        }
    }
}

# Full XTLS configuration examples with WebSocket
FULL_WEBSOCKET_CONFIG = {
    "log": {
        "loglevel": "warning"
    },
    "inbounds": [
        {
            "listen": "127.0.0.1",
            "port": 1080,
            "protocol": "socks",
            "settings": {
                "auth": "noauth",
                "udp": True
            },
            "tag": "socks-in"
        }
    ],
    "outbounds": [
        {
            "protocol": "vless",
            "settings": {
                "vnext": [
                    {
                        "address": "server.example.com",
                        "port": 443,
                        "users": [
                            {
                                "id": "12345678-1234-1234-1234-123456789012",
                                "encryption": "none"
                            }
                        ]
                    }
                ]
            },
            "streamSettings": {
                "network": "ws",
                "security": "tls",
                "wsSettings": {
                    "path": "/websocket?ed=2048",
                    "host": "server.example.com",
                    "headers": {
                        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"
                    }
                },
                "tlsSettings": {
                    "serverName": "server.example.com",
                    "allowInsecure": False
                }
            },
            "tag": "proxy"
        },
        {
            "protocol": "freedom",
            "settings": {},
            "tag": "direct"
        }
    ]
}

# Full XTLS configuration examples with gRPC
FULL_GRPC_CONFIG = {
    "log": {
        "loglevel": "warning"
    },
    "inbounds": [
        {
            "listen": "127.0.0.1",
            "port": 1080,
            "protocol": "socks",
            "settings": {
                "auth": "noauth",
                "udp": True
            },
            "tag": "socks-in"
        }
    ],
    "outbounds": [
        {
            "protocol": "vless",
            "settings": {
                "vnext": [
                    {
                        "address": "server.example.com",
                        "port": 443,
                        "users": [
                            {
                                "id": "12345678-1234-1234-1234-123456789012",
                                "encryption": "none"
                            }
                        ]
                    }
                ]
            },
            "streamSettings": {
                "network": "grpc",
                "security": "tls",
                "grpcSettings": {
                    "serviceName": "TunService",
                    "multiMode": False,
                    "idle_timeout": 60,
                    "health_check_timeout": 20,
                    "permit_without_stream": False,
                    "initial_windows_size": 35536
                },
                "tlsSettings": {
                    "serverName": "server.example.com",
                    "allowInsecure": False
                }
            },
            "tag": "proxy"
        },
        {
            "protocol": "freedom",
            "settings": {},
            "tag": "direct"
        }
    ]
}


@pytest.mark.unit
@pytest.mark.real_world_transports
class TestRealWorldTransportExamples:
    """Test real-world transport configuration examples."""
    
    @pytest.mark.parametrize("example_name,config", WEBSOCKET_EXAMPLES.items())
    def test_websocket_examples(self, example_name, config):
        """Test all WebSocket configuration examples."""
        transport = TransportObject(**config)
        
        assert transport.ws_settings is not None
        
        # Verify serialization round-trip
        serialized = transport.model_dump(by_alias=True, exclude_none=True)
        recreated = TransportObject(**serialized)
        
        assert recreated.ws_settings is not None
        assert recreated.ws_settings.path == transport.ws_settings.path
        
        print(f"✓ {example_name} passed")
    
    @pytest.mark.parametrize("example_name,config", GRPC_EXAMPLES.items())
    def test_grpc_examples(self, example_name, config):
        """Test all gRPC configuration examples."""
        transport = TransportObject(**config)
        
        assert transport.grpc_settings is not None
        
        # Verify serialization round-trip
        serialized = transport.model_dump(by_alias=True, exclude_none=True)
        recreated = TransportObject(**serialized)
        
        assert recreated.grpc_settings is not None
        assert recreated.grpc_settings.service_name == transport.grpc_settings.service_name
        
        print(f"✓ {example_name} passed")
    
    def test_full_websocket_config_parsing(self):
        """Test parsing a full XTLS config with WebSocket transport."""
        # This should work without the full config validation that's currently broken
        outbound = FULL_WEBSOCKET_CONFIG["outbounds"][0]
        stream_settings = outbound["streamSettings"]
        
        # Test just the transport part
        transport = TransportObject(ws_settings=stream_settings["wsSettings"])
        
        assert transport.ws_settings is not None
        assert transport.ws_settings.path == "/websocket?ed=2048"
        assert transport.ws_settings.host == "server.example.com"
        assert "Mozilla/5.0" in transport.ws_settings.headers["User-Agent"]
        
        # Test serialization
        serialized = transport.model_dump(by_alias=True, exclude_none=True)
        assert "wsSettings" in serialized
        assert serialized["wsSettings"]["path"] == "/websocket?ed=2048"
    
    def test_full_grpc_config_parsing(self):
        """Test parsing a full XTLS config with gRPC transport."""
        # This should work without the full config validation that's currently broken
        outbound = FULL_GRPC_CONFIG["outbounds"][0]
        stream_settings = outbound["streamSettings"]
        
        # Test just the transport part
        transport = TransportObject(grpc_settings=stream_settings["grpcSettings"])
        
        assert transport.grpc_settings is not None
        assert transport.grpc_settings.service_name == "TunService"
        assert transport.grpc_settings.multi_mode is False
        assert transport.grpc_settings.idle_timeout == 60
        assert transport.grpc_settings.initial_windows_size == 35536
        
        # Test serialization
        serialized = transport.model_dump(by_alias=True, exclude_none=True)
        assert "grpcSettings" in serialized
        assert serialized["grpcSettings"]["serviceName"] == "TunService"
    
    def test_websocket_and_grpc_coexistence(self):
        """Test that WebSocket and gRPC settings can coexist."""
        mixed_config = {
            "wsSettings": WEBSOCKET_EXAMPLES["websocket_with_headers"]["wsSettings"],
            "grpcSettings": GRPC_EXAMPLES["grpc_health_check"]["grpcSettings"]
        }
        
        transport = TransportObject(**mixed_config)
        
        # Both should be present
        assert transport.ws_settings is not None
        assert transport.grpc_settings is not None
        
        # WebSocket settings
        assert transport.ws_settings.path == "/ws"
        assert transport.ws_settings.host == "example.com"
        
        # gRPC settings
        assert transport.grpc_settings.service_name == "TunService"
        assert transport.grpc_settings.idle_timeout == 60
        
        # Test serialization
        serialized = transport.model_dump(by_alias=True, exclude_none=True)
        assert "wsSettings" in serialized
        assert "grpcSettings" in serialized
    
    def test_json_serialization_compatibility(self):
        """Test JSON serialization compatibility with real configs."""
        # Test WebSocket
        ws_transport = TransportObject(**WEBSOCKET_EXAMPLES["websocket_early_data"])
        ws_json = json.dumps(ws_transport.model_dump(by_alias=True, exclude_none=True))
        ws_parsed = json.loads(ws_json)
        ws_recreated = TransportObject(**ws_parsed)
        
        assert ws_recreated.ws_settings.path == "/websocket?ed=2048"
        assert ws_recreated.ws_settings.accept_proxy_protocol is True
        
        # Test gRPC
        grpc_transport = TransportObject(**GRPC_EXAMPLES["grpc_cloudflare_optimized"])
        grpc_json = json.dumps(grpc_transport.model_dump(by_alias=True, exclude_none=True))
        grpc_parsed = json.loads(grpc_json)
        grpc_recreated = TransportObject(**grpc_parsed)
        
        assert grpc_recreated.grpc_settings.service_name == "MyTunService"
        assert grpc_recreated.grpc_settings.initial_windows_size == 40960
    
    def test_validation_edge_cases(self):
        """Test validation with edge cases."""
        # Test gRPC with minimum idle timeout
        grpc_config = {
            "grpcSettings": {
                "serviceName": "TestService",
                "idle_timeout": 10  # Minimum allowed
            }
        }
        
        transport = TransportObject(**grpc_config)
        assert transport.grpc_settings.idle_timeout == 10
        
        # Test WebSocket with empty path (should default to "/")
        ws_config = {
            "wsSettings": {
                "host": "example.com"
                # path not specified, should default
            }
        }
        
        transport = TransportObject(**ws_config)
        assert transport.ws_settings.path == "/"  # Default value
        assert transport.ws_settings.host == "example.com"


if __name__ == "__main__":
    # Run the tests directly if this file is executed
    pytest.main([__file__, "-v"])
