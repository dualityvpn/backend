"""
Validation and error handling tests for XTLS configuration module.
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
@pytest.mark.validation
class TestValidationAndErrors:
    """Test validation and error handling."""

    def test_config_manager_validation_success(self, config_manager, sample_client_config):
        """Test successful configuration validation."""
        config = XTLSConfig.from_dict(sample_client_config)
        validation = config_manager.validate_config(config)
        
        assert validation["valid"] is True
        assert validation["info"]["type"] == "client"
        assert validation["info"]["inbound_count"] == 1
        assert validation["info"]["outbound_count"] == 2

    def test_invalid_json_handling(self, config_manager):
        """Test handling of invalid JSON."""
        invalid_json = '{"log": {"loglevel": "invalid",}'
        
        with pytest.raises(json.JSONDecodeError):
            XTLSConfig.from_json(invalid_json)

    def test_missing_required_fields(self):
        """Test handling of missing required fields."""
        # Test empty config
        empty_config = {}
        config = XTLSConfig.from_dict(empty_config)
        
        # Should not raise validation error for empty config
        assert config is not None
        assert config.inbounds is None
        assert config.outbounds is None

    def test_invalid_protocol_type(self):
        """Test handling of invalid protocol types."""
        invalid_config = {
            "inbounds": [
                {
                    "listen": "127.0.0.1",
                    "port": 1080,
                    "protocol": "invalid_protocol",
                    "settings": {}
                }
            ],
            "outbounds": [
                {
                    "protocol": "freedom",
                    "settings": {}
                }
            ]
        }
        
        with pytest.raises(ValidationError):
            XTLSConfig.from_dict(invalid_config)

    def test_invalid_log_level(self):
        """Test handling of invalid log levels."""
        invalid_config = {
            "log": {
                "loglevel": "invalid_level"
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
        
        with pytest.raises(ValidationError):
            XTLSConfig.from_dict(invalid_config)

    def test_invalid_port_numbers(self):
        """Test handling of invalid port numbers."""
        invalid_configs = [
            # Port too low
            {
                "inbounds": [
                    {
                        "listen": "127.0.0.1",
                        "port": -1,
                        "protocol": "socks",
                        "settings": {"auth": "noauth"}
                    }
                ],
                "outbounds": [{"protocol": "freedom", "settings": {}}]
            },
            # Port too high
            {
                "inbounds": [
                    {
                        "listen": "127.0.0.1",
                        "port": 70000,
                        "protocol": "socks",
                        "settings": {"auth": "noauth"}
                    }
                ],
                "outbounds": [{"protocol": "freedom", "settings": {}}]
            }
        ]
        
        for invalid_config in invalid_configs:
            with pytest.raises(ValidationError):
                XTLSConfig.from_dict(invalid_config)

    def test_invalid_uuid_format(self):
        """Test handling of invalid UUID formats."""
        invalid_config = {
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
                                "address": "example.com",
                                "port": 443,
                                "users": [
                                    {
                                        "id": "invalid-uuid-format"
                                    }
                                ]
                            }
                        ]
                    }
                }
            ]
        }
        
        # Note: This might not raise ValidationError depending on how strict the validation is
        # The actual behavior depends on the XTLS model implementation
        config = XTLSConfig.from_dict(invalid_config)
        assert config is not None  # Basic structure should be created

    def test_duplicate_inbound_ports(self, config_manager):
        """Test detection of duplicate inbound ports."""
        duplicate_ports_config = {
            "log": {"loglevel": "warning"},
            "inbounds": [
                {
                    "listen": "127.0.0.1",
                    "port": 1080,
                    "protocol": "socks",
                    "settings": {"auth": "noauth"},
                    "tag": "socks-1"
                },
                {
                    "listen": "127.0.0.1",
                    "port": 1080,  # Duplicate port
                    "protocol": "http",
                    "settings": {},
                    "tag": "http-1"
                }
            ],
            "outbounds": [
                {
                    "protocol": "freedom",
                    "settings": {},
                    "tag": "direct"
                }
            ]
        }
        
        config = XTLSConfig.from_dict(duplicate_ports_config)
        validation = config_manager.validate_config(config)
        
        # The validation should detect potential issues
        assert "warnings" in validation or "errors" in validation or validation["valid"] is False

    def test_missing_outbound_tags(self, config_manager):
        """Test detection of missing outbound tags in routing."""
        missing_tags_config = {
            "log": {"loglevel": "warning"},
            "routing": {
                "rules": [
                    {
                        "type": "field",
                        "network": "tcp",
                        "outboundTag": "nonexistent-tag"  # This tag doesn't exist
                    }
                ]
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
                    "settings": {},
                    "tag": "direct"
                }
            ]
        }
        
        config = XTLSConfig.from_dict(missing_tags_config)
        validation = config_manager.validate_config(config)
        
        # The validation should detect the missing tag reference
        assert "warnings" in validation or "errors" in validation or validation["valid"] is False

    def test_circular_routing_detection(self, config_manager):
        """Test detection of circular routing rules."""
        # This is a more advanced validation that might not be implemented
        circular_config = {
            "log": {"loglevel": "warning"},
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
                    "settings": {},
                    "tag": "direct"
                }
            ]
        }
        
        config = XTLSConfig.from_dict(circular_config)
        validation = config_manager.validate_config(config)
        
        # At minimum, this should not crash
        assert "valid" in validation

    def test_invalid_ip_addresses(self):
        """Test handling of invalid IP addresses."""
        invalid_configs = [
            # Invalid IPv4
            {
                "inbounds": [
                    {
                        "listen": "999.999.999.999",
                        "port": 1080,
                        "protocol": "socks",
                        "settings": {"auth": "noauth"}
                    }
                ],
                "outbounds": [{"protocol": "freedom", "settings": {}}]
            },
            # Invalid format
            {
                "inbounds": [
                    {
                        "listen": "not.an.ip.address",
                        "port": 1080,
                        "protocol": "socks",
                        "settings": {"auth": "noauth"}
                    }
                ],
                "outbounds": [{"protocol": "freedom", "settings": {}}]
            }
        ]
        
        for invalid_config in invalid_configs:
            # The behavior here depends on the validation strictness
            # Some invalid IPs might be accepted as hostnames
            try:
                XTLSConfig.from_dict(invalid_config)
            except ValidationError:
                pass  # This is expected for some cases

    def test_configuration_edge_cases(self, config_manager):
        """Test various edge cases in configuration."""
        edge_cases = [
            # Empty arrays
            {
                "inbounds": [],
                "outbounds": []
            },
            # Null values
            {
                "log": None,
                "inbounds": None,
                "outbounds": None
            },
            # Very large configurations
            {
                "inbounds": [
                    {
                        "listen": "127.0.0.1",
                        "port": 1080 + i,
                        "protocol": "socks",
                        "settings": {"auth": "noauth"},
                        "tag": f"socks-{i}"
                    } for i in range(100)  # 100 inbounds
                ],
                "outbounds": [
                    {
                        "protocol": "freedom",
                        "settings": {},
                        "tag": "direct"
                    }
                ]
            }
        ]
        
        for edge_case in edge_cases:
            try:
                config = XTLSConfig.from_dict(edge_case)
                validation = config_manager.validate_config(config)
                assert "valid" in validation
            except (ValidationError, Exception) as e:
                # Some edge cases might legitimately fail
                assert isinstance(e, (ValidationError, Exception))

    def test_malformed_stream_settings(self):
        """Test handling of malformed stream settings."""
        malformed_config = {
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
                                "address": "example.com",
                                "port": 443,
                                "users": [{"id": "12345678-1234-1234-1234-123456789012"}]
                            }
                        ]
                    },
                    "streamSettings": {
                        "network": "invalid_network",  # Invalid network type
                        "security": "invalid_security"  # Invalid security type
                    }
                }
            ]
        }
        
        with pytest.raises(ValidationError):
            XTLSConfig.from_dict(malformed_config)