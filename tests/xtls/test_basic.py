"""
Basic functionality tests for XTLS configuration module.
"""

import pytest
import json
from pathlib import Path
from pydantic import ValidationError

from sdk.xtls import (
    XTLSConfig, XTLSConfigManager,
    InboundObject, OutboundObject, LogObject,
    RoutingObject, RoutingRuleObject,
    ProtocolType, LogLevel
)


@pytest.mark.unit
@pytest.mark.basic
class TestBasicFunctionality:
    """Test basic functionality of XTLS configuration module."""

    def test_module_imports(self):
        """Test that all required modules import correctly."""
        from sdk.xtls import (
            XTLSConfig, XTLSConfigManager,
            InboundObject, OutboundObject, LogObject,
            RoutingObject, RoutingRuleObject,
            ProtocolType, LogLevel
        )
        
        assert XTLSConfig is not None
        assert XTLSConfigManager is not None
        assert InboundObject is not None
        assert OutboundObject is not None
        assert LogObject is not None

    def test_config_manager_creation(self, config_manager):
        """Test configuration manager instantiation."""
        assert config_manager is not None
        assert isinstance(config_manager, XTLSConfigManager)

    def test_empty_config_creation(self):
        """Test creating an empty XTLS configuration."""
        config = XTLSConfig()
        assert config is not None
        assert config.log is None
        assert config.inbounds is None
        assert config.outbounds is None

    def test_config_json_serialization(self, sample_client_config):
        """Test JSON serialization and deserialization."""
        # Create config from dict
        config = XTLSConfig.from_dict(sample_client_config)
        
        # Test JSON export
        json_str = config.to_json(indent=2)
        assert json_str is not None
        assert isinstance(json_str, str)
        
        # Validate JSON structure
        parsed_json = json.loads(json_str)
        assert "log" in parsed_json
        assert "inbounds" in parsed_json
        assert "outbounds" in parsed_json
        
        # Test JSON import
        config_restored = XTLSConfig.from_json(json_str)
        assert config_restored is not None
        assert config_restored.log.loglevel == LogLevel.WARNING

    def test_config_dict_serialization(self, sample_client_config):
        """Test dictionary serialization and deserialization."""
        # Create config from dict
        config = XTLSConfig.from_dict(sample_client_config)
        
        # Test dict export
        config_dict = config.to_dict()
        assert config_dict is not None
        assert isinstance(config_dict, dict)
        assert "log" in config_dict
        assert "inbounds" in config_dict
        assert "outbounds" in config_dict
        
        # Test dict import
        config_restored = XTLSConfig.from_dict(config_dict)
        assert config_restored is not None
        assert config_restored.log.loglevel == LogLevel.WARNING

    def test_client_config_detection(self, sample_client_config):
        """Test client configuration detection."""
        config = XTLSConfig.from_dict(sample_client_config)
        
        assert config.is_client_config() is True
        assert config.is_server_config() is False

    def test_server_config_detection(self, sample_server_config):
        """Test server configuration detection."""
        config = XTLSConfig.from_dict(sample_server_config)
        
        assert config.is_server_config() is True
        assert config.is_client_config() is False

    def test_client_template_creation(self, config_manager):
        """Test client template creation via manager."""
        client_config = config_manager.create_client_template(
            local_port=1080,
            server_address="test.example.com",
            server_port=443,
            protocol="vless",
            user_id="12345678-1234-1234-1234-123456789012"
        )
        
        assert client_config is not None
        assert client_config.is_client_config() is True
        assert len(client_config.inbounds) >= 1
        assert len(client_config.outbounds) >= 1
        assert client_config.inbounds[0].port == 1080
        assert client_config.inbounds[0].protocol == ProtocolType.SOCKS

    def test_server_template_creation(self, config_manager):
        """Test server template creation via manager."""
        server_config = config_manager.create_server_template(
            listen_port=443,
            protocol="vless",
            user_id="12345678-1234-1234-1234-123456789012"
        )
        
        assert server_config is not None
        assert server_config.is_server_config() is True
        assert len(server_config.inbounds) >= 1
        assert len(server_config.outbounds) >= 1
        assert server_config.inbounds[0].port == 443
        assert server_config.inbounds[0].protocol == ProtocolType.VLESS

    def test_config_validation(self, config_manager, sample_client_config):
        """Test configuration validation."""
        config = XTLSConfig.from_dict(sample_client_config)
        validation = config_manager.validate_config(config)
        
        assert validation is not None
        assert isinstance(validation, dict)
        assert "valid" in validation
        assert "info" in validation
        assert validation["valid"] is True
        assert validation["info"]["type"] == "client"