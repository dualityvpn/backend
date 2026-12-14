"""
Protocol-specific tests for XTLS configuration module.
"""

import pytest
import json
from pathlib import Path
from pydantic import ValidationError

from sdk.xtls import (
    XTLSConfig, XTLSConfigManager,
    ProtocolType, LogLevel
)


@pytest.mark.unit
@pytest.mark.protocols
class TestProtocolConfigurations:
    """Test different protocol configurations."""

    def test_vless_config_parsing(self, sample_client_config):
        """Test VLESS protocol configuration parsing."""
        config = XTLSConfig.from_dict(sample_client_config)
        
        # Verify VLESS outbound
        vless_outbound = next(
            (out for out in config.outbounds if out.protocol == ProtocolType.VLESS),
            None
        )
        assert vless_outbound is not None
        assert vless_outbound.tag == "proxy"
        assert "vnext" in vless_outbound.settings
        
        # Verify user configuration
        vnext = vless_outbound.settings["vnext"][0]
        assert vnext["address"] == "server.example.com"
        assert vnext["port"] == 443
        assert "users" in vnext
        assert len(vnext["users"]) == 1
        assert vnext["users"][0]["id"] == "12345678-1234-1234-1234-123456789012"

    def test_vmess_config_parsing(self, vmess_config):
        """Test VMess protocol configuration parsing."""
        config = XTLSConfig.from_dict(vmess_config)
        
        # Verify VMess outbound
        vmess_outbound = config.outbounds[0]
        assert vmess_outbound.protocol == ProtocolType.VMESS
        assert "vnext" in vmess_outbound.settings
        
        # Verify user configuration
        vnext = vmess_outbound.settings["vnext"][0]
        assert vnext["address"] == "example.com"
        assert vnext["port"] == 443
        user = vnext["users"][0]
        assert user["id"] == "90e4903e-66a4-45f7-abda-fd5d5ed7f797"
        assert user["alterId"] == 0
        assert user["security"] == "none"
        
        # Verify stream settings
        stream_settings = vmess_outbound.stream_settings
        assert stream_settings.network == "tcp"
        assert stream_settings.security == "tls"
        assert stream_settings.tcp_settings is not None
        assert stream_settings.tls_settings is not None

    def test_trojan_config_parsing(self, trojan_config):
        """Test Trojan protocol configuration parsing."""
        config = XTLSConfig.from_dict(trojan_config)
        
        # Verify Trojan outbound
        trojan_outbound = config.outbounds[0]
        assert trojan_outbound.protocol == ProtocolType.TROJAN
        assert "servers" in trojan_outbound.settings
        
        # Verify server configuration
        server = trojan_outbound.settings["servers"][0]
        assert server["address"] == "trojan.example.com"
        assert server["port"] == 443
        assert server["password"] == "your_password_here"
        
        # Verify stream settings
        stream_settings = trojan_outbound.stream_settings
        assert stream_settings.network == "tcp"
        assert stream_settings.security == "tls"

    def test_socks_inbound_parsing(self, sample_client_config):
        """Test SOCKS inbound configuration parsing."""
        config = XTLSConfig.from_dict(sample_client_config)
        
        # Verify SOCKS inbound
        socks_inbound = config.inbounds[0]
        assert socks_inbound.protocol == ProtocolType.SOCKS
        assert socks_inbound.listen == "127.0.0.1"
        assert socks_inbound.port == 1080
        assert socks_inbound.tag == "socks-in"
        
        # Verify SOCKS settings
        settings = socks_inbound.settings
        assert settings["auth"] == "noauth"
        assert settings["udp"] is True

    def test_freedom_outbound_parsing(self, sample_client_config):
        """Test Freedom protocol outbound parsing."""
        config = XTLSConfig.from_dict(sample_client_config)
        
        # Verify Freedom outbound
        freedom_outbound = next(
            (out for out in config.outbounds if out.protocol == ProtocolType.FREEDOM),
            None
        )
        assert freedom_outbound is not None
        assert freedom_outbound.tag == "direct"
        assert freedom_outbound.settings == {}

    def test_multiple_protocols_support(self, load_balancer_config):
        """Test configuration with multiple protocols."""
        config = XTLSConfig.from_dict(load_balancer_config)
        
        # Should have VLESS and VMess outbounds
        protocols = [out.protocol for out in config.outbounds]
        assert ProtocolType.VLESS in protocols
        assert ProtocolType.VMESS in protocols
        assert ProtocolType.FREEDOM in protocols
        
        # Verify different tags
        tags = [out.tag for out in config.outbounds]
        assert "proxy-1" in tags
        assert "proxy-2" in tags
        assert "proxy-3" in tags
        assert "direct" in tags

    def test_transport_configurations(self):
        """Test different transport layer configurations."""
        # Test WebSocket transport
        ws_config = {
            "inbounds": [
                {
                    "listen": "127.0.0.1",
                    "port": 1080,
                    "protocol": "socks",
                    "settings": {"auth": "noauth"}
                }
            ],
            "outbounds": [
                {
                    "protocol": "vless",
                    "settings": {
                        "vnext": [
                            {
                                "address": "ws.example.com",
                                "port": 443,
                                "users": [{"id": "12345678-1234-1234-1234-123456789012"}]
                            }
                        ]
                    },
                    "streamSettings": {
                        "network": "ws",
                        "wsSettings": {
                            "path": "/websocket",
                            "headers": {"Host": "ws.example.com"}
                        },
                        "security": "tls"
                    }
                }
            ]
        }
        
        config = XTLSConfig.from_dict(ws_config)
        outbound = config.outbounds[0]
        stream_settings = outbound.stream_settings
        
        assert stream_settings.network == "ws"
        assert stream_settings.ws_settings is not None
        assert stream_settings.ws_settings.path == "/websocket"
        assert stream_settings.ws_settings.headers["Host"] == "ws.example.com"

    def test_grpc_transport_configuration(self, grpc_config):
        """Test gRPC transport configuration."""
        config = XTLSConfig.from_dict(grpc_config)
        
        outbound = config.outbounds[0]
        stream_settings = outbound.stream_settings
        
        assert stream_settings.network == "grpc"
        assert stream_settings.grpc_settings is not None
        assert stream_settings.grpc_settings.service_name == "TunService"
        assert stream_settings.security == "tls"

    def test_xtls_security_configuration(self, sample_client_config):
        """Test XTLS security configuration."""
        config = XTLSConfig.from_dict(sample_client_config)
        
        vless_outbound = next(
            (out for out in config.outbounds if out.protocol == ProtocolType.VLESS),
            None
        )
        
        stream_settings = vless_outbound.stream_settings
        assert stream_settings.security == "xtls"
        assert stream_settings.xtls_settings is not None
        
        xtls_settings = stream_settings.xtls_settings
        assert xtls_settings.allow_insecure is False
        assert xtls_settings.server_name == "server.example.com"

    def test_tls_security_configuration(self, vmess_config):
        """Test TLS security configuration."""
        config = XTLSConfig.from_dict(vmess_config)
        
        outbound = config.outbounds[0]
        stream_settings = outbound.stream_settings
        
        assert stream_settings.security == "tls"
        assert stream_settings.tls_settings is not None
        
        tls_settings = stream_settings.tls_settings
        assert tls_settings.allow_insecure is False
        assert tls_settings.fingerprint == "chrome"