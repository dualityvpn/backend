"""
Advanced feature tests for XTLS configuration module.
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
@pytest.mark.advanced
class TestAdvancedFeatures:
    """Test advanced XTLS features."""

    def test_routing_rules(self, complex_routing_config):
        """Test routing rule configuration."""
        config = XTLSConfig.from_dict(complex_routing_config)
        
        assert config.routing is not None
        assert config.routing.domain_strategy == "IPIfNonMatch"
        assert len(config.routing.rules) == 6
        
        # Test different rule types
        rules = config.routing.rules
        
        # Ad blocking rule
        ad_rule = rules[0]
        assert ad_rule.type == "field"
        assert "geosite:category-ads-all" in ad_rule.domain
        assert ad_rule.outbound_tag == "block"
        
        # CN domain rule
        cn_rule = rules[1]
        assert "geosite:cn" in cn_rule.domain
        assert cn_rule.outbound_tag == "direct"
        
        # Private IP rule
        private_rule = rules[3]
        assert "geoip:private" in private_rule.ip
        assert private_rule.outbound_tag == "direct"
        
        # Protocol rule
        protocol_rule = rules[4]
        assert "bittorrent" in protocol_rule.protocol
        assert protocol_rule.outbound_tag == "direct"

    def test_dns_configuration(self, complex_routing_config):
        """Test DNS server configuration."""
        config = XTLSConfig.from_dict(complex_routing_config)
        
        assert config.dns is not None
        assert len(config.dns.servers) == 3
        
        servers = config.dns.servers
        
        # Check first server configuration
        server1 = servers[0]
        assert server1.address == "1.1.1.1"
        assert "geosite:category-ads-all" in server1.domains
        
        # Check second server configuration
        server2 = servers[1]
        assert server2.address == "8.8.8.8"
        assert "geosite:google" in server2.domains
        
        # Check third server (simple string)
        assert servers[2] == "localhost"

    def test_load_balancer_configuration(self, load_balancer_config):
        """Test load balancer configuration."""
        config = XTLSConfig.from_dict(load_balancer_config)
        
        assert config.routing is not None
        assert config.routing.balancers is not None
        assert len(config.routing.balancers) == 1
        
        balancer = config.routing.balancers[0]
        assert balancer.tag == "proxy-balancer"
        assert "proxy-1" in balancer.selector
        assert "proxy-2" in balancer.selector
        assert "proxy-3" in balancer.selector
        assert balancer.strategy["type"] == "random"
        
        # Check balancer rule
        rule = config.routing.rules[0]
        assert rule.balancer_tag == "proxy-balancer"
        assert rule.network == "tcp,udp"

    def test_multiplexing_configuration(self, mux_config):
        """Test multiplexing (Mux) configuration."""
        config = XTLSConfig.from_dict(mux_config)
        
        vmess_outbound = config.outbounds[0]
        assert vmess_outbound.protocol == ProtocolType.VMESS
        assert vmess_outbound.mux is not None
        
        mux_settings = vmess_outbound.mux
        assert mux_settings.enabled is True
        assert mux_settings.concurrency == 16
        assert mux_settings.xudp_concurrency == 8
        assert mux_settings.xudp_proxy_udp443 == "reject"

    def test_sniffing_configuration(self, multi_inbound_config):
        """Test traffic sniffing configuration."""
        config = XTLSConfig.from_dict(multi_inbound_config)
        
        socks_inbound = config.inbounds[0]
        assert socks_inbound.sniffing is not None
        
        sniffing = socks_inbound.sniffing
        assert sniffing.enabled is True
        assert "http" in sniffing.dest_override
        assert "tls" in sniffing.dest_override

    def test_fakedns_configuration(self, fakedns_config):
        """Test FakeDNS configuration."""
        config = XTLSConfig.from_dict(fakedns_config)
        
        # Check FakeDNS configuration
        assert config.fakedns is not None
        assert config.fakedns.ip_pool == "198.18.0.0/15"
        assert config.fakedns.pool_size == 10000
        
        # Check DNS servers include fakedns
        assert config.dns is not None
        assert "fakedns" in config.dns.servers
        
        # Check sniffing includes fakedns
        socks_inbound = config.inbounds[0]
        sniffing = socks_inbound.sniffing
        assert "fakedns" in sniffing.dest_override

    def test_observatory_configuration(self, observatory_config):
        """Test observatory monitoring configuration."""
        config = XTLSConfig.from_dict(observatory_config)
        
        # Check observatory configuration
        assert config.observatory is not None
        observatory = config.observatory
        assert "proxy-1" in observatory.subject_selector
        assert "proxy-2" in observatory.subject_selector
        assert observatory.probe_url == "https://api.v2fly.org/checkConnection.php"
        assert observatory.probe_interval == "1m"
        assert observatory.enable_concurrency is True
        
        # Check burst observatory
        assert config.burst_observatory is not None
        burst_obs = config.burst_observatory
        assert "proxy-1" in burst_obs.subject_selector
        assert "proxy-2" in burst_obs.subject_selector
        assert burst_obs.ping_config is not None

    def test_multiple_inbound_protocols(self, multi_inbound_config):
        """Test configuration with multiple inbound protocols."""
        config = XTLSConfig.from_dict(multi_inbound_config)
        
        assert len(config.inbounds) == 3
        
        # SOCKS inbound
        socks_inbound = config.inbounds[0]
        assert socks_inbound.protocol == ProtocolType.SOCKS
        assert socks_inbound.port == 1080
        assert socks_inbound.tag == "socks-in"
        
        # HTTP inbound
        http_inbound = config.inbounds[1]
        assert http_inbound.protocol == ProtocolType.HTTP
        assert http_inbound.port == 8080
        assert http_inbound.tag == "http-in"
        
        # Dokodemo-door inbound
        doko_inbound = config.inbounds[2]
        assert doko_inbound.protocol == ProtocolType.DOKODEMO_DOOR
        assert doko_inbound.port == 8081
        assert doko_inbound.tag == "dns-in"
        assert doko_inbound.settings["address"] == "1.1.1.1"
        assert doko_inbound.settings["port"] == 53
        assert doko_inbound.settings["network"] == "udp"

    def test_logging_configuration(self, complex_routing_config):
        """Test logging configuration."""
        config = XTLSConfig.from_dict(complex_routing_config)
        
        assert config.log is not None
        assert config.log.loglevel == LogLevel.INFO
        assert config.log.dns_log is True

    def test_blackhole_outbound(self, complex_routing_config):
        """Test blackhole outbound configuration."""
        config = XTLSConfig.from_dict(complex_routing_config)
        
        blackhole_outbound = next(
            (out for out in config.outbounds if out.protocol == ProtocolType.BLACKHOLE),
            None
        )
        assert blackhole_outbound is not None
        assert blackhole_outbound.tag == "block"
        assert blackhole_outbound.settings == {}

    def test_port_range_configuration(self, complex_routing_config):
        """Test port range in routing rules."""
        config = XTLSConfig.from_dict(complex_routing_config)
        
        # Find the port range rule
        port_rule = next(
            (rule for rule in config.routing.rules if rule.port),
            None
        )
        assert port_rule is not None
        assert port_rule.port == "0-65535"
        assert port_rule.outbound_tag == "proxy"

    def test_policy_configuration(self, config_manager):
        """Test policy configuration creation."""
        # Create a config with policy settings
        policy_config = {
            "log": {"loglevel": "info"},
            "policy": {
                "levels": {
                    "0": {
                        "uplinkOnly": 0,
                        "downlinkOnly": 0,
                        "statsUserUplink": True,
                        "statsUserDownlink": True,
                        "handshake": 4,
                        "connIdle": 300,
                        "uplinkOnly": 0,
                        "downlinkOnly": 0,
                        "bufferSize": 4096
                    }
                },
                "system": {
                    "statsInboundUplink": True,
                    "statsInboundDownlink": True
                }
            },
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
                    "protocol": "freedom",
                    "settings": {}
                }
            ]
        }
        
        config = XTLSConfig.from_dict(policy_config)
        assert config.policy is not None
        
        # Validate policy settings exist
        policy = config.policy
        assert hasattr(policy, 'levels') or 'levels' in policy.model_dump(by_alias=True)
        assert hasattr(policy, 'system') or 'system' in policy.model_dump(by_alias=True)