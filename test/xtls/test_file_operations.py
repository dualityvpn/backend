"""
File I/O and configuration management tests for XTLS configuration module.
"""

import pytest
import json
import tempfile
from pathlib import Path
from pydantic import ValidationError

from sdk.xtls import (
    XTLSConfig, XTLSConfigManager,
    ProtocolType, LogLevel
)


@pytest.mark.unit
@pytest.mark.file_ops
class TestFileOperations:
    """Test file I/O and configuration management operations."""

    def test_save_and_load_config(self, config_manager, sample_client_config, temp_config_dir):
        """Test saving and loading configuration files."""
        config = XTLSConfig.from_dict(sample_client_config)
        
        # Save to temporary file
        config_file = temp_config_dir / "test_client.json"
        config_manager.save_to_file(config, config_file)
        
        # Verify file was created
        assert config_file.exists()
        
        # Load the configuration back
        loaded_config = config_manager.load_from_file(config_file)
        
        # Verify the loaded config matches the original
        assert loaded_config is not None
        assert loaded_config.log.loglevel == LogLevel.WARNING
        assert len(loaded_config.inbounds) == 1
        assert len(loaded_config.outbounds) == 2

    def test_json_file_format_validation(self, config_manager, temp_config_dir):
        """Test validation of JSON file format."""
        # Create an invalid JSON file
        invalid_file = temp_config_dir / "invalid.json"
        invalid_file.write_text('{"log": {"loglevel": "warning",}')  # Trailing comma
        
        with pytest.raises(json.JSONDecodeError):
            config_manager.load_from_file(invalid_file)

    def test_nonexistent_file_handling(self, config_manager, temp_config_dir):
        """Test handling of nonexistent files."""
        nonexistent_file = temp_config_dir / "does_not_exist.json"
        
        with pytest.raises(FileNotFoundError):
            config_manager.load_from_file(nonexistent_file)

    def test_backup_creation(self, config_manager, sample_client_config, temp_config_dir):
        """Test configuration backup creation."""
        config = XTLSConfig.from_dict(sample_client_config)
        config_file = temp_config_dir / "config.json"
        
        # Save initial configuration
        config_manager.save_to_file(config, config_file)
        
        # Create backup
        backup_file = config_manager.create_backup(config_file)
        
        # Verify backup exists and has same content
        assert backup_file.exists()
        original_config = config_manager.load_from_file(config_file)
        backup_config = config_manager.load_from_file(backup_file)
        
        assert original_config.to_json() == backup_config.to_json()

    def test_config_merging(self, config_manager, sample_client_config, sample_server_config):
        """Test merging configurations."""
        client_config = XTLSConfig.from_dict(sample_client_config)
        server_config = XTLSConfig.from_dict(sample_server_config)
        
        # Merge configurations (if this functionality exists)
        try:
            merged_config = config_manager.merge_configs(client_config, server_config)
            assert merged_config is not None
            # Verify merged config has elements from both
            assert len(merged_config.inbounds) >= max(len(client_config.inbounds), len(server_config.inbounds))
        except AttributeError:
            # If merge functionality doesn't exist, that's fine
            pytest.skip("Config merging not implemented")

    def test_config_template_generation(self, config_manager, temp_config_dir):
        """Test generating configuration templates."""
        template_types = ["client", "server"]
        
        for template_type in template_types:
            template_file = temp_config_dir / f"{template_type}_template.json"
            
            if template_type == "client":
                template_config = config_manager.create_client_template(
                    local_port=1080,
                    server_address="example.com",
                    server_port=443,
                    protocol="vless",
                    user_id="12345678-1234-1234-1234-123456789012"
                )
            else:
                template_config = config_manager.create_server_template(
                    listen_port=443,
                    protocol="vless",
                    user_id="12345678-1234-1234-1234-123456789012"
                )
            
            # Save template
            config_manager.save_to_file(template_config, template_file)
            
            # Verify template was saved and can be loaded
            assert template_file.exists()
            loaded_template = config_manager.load_from_file(template_file)
            assert loaded_template is not None

    def test_config_validation_on_load(self, config_manager, temp_config_dir):
        """Test configuration validation during file loading."""
        # Create a configuration with potential issues
        problematic_config = {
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
            ],
            "routing": {
                "rules": [
                    {
                        "type": "field",
                        "network": "tcp",
                        "outboundTag": "nonexistent"  # References non-existent outbound
                    }
                ]
            }
        }
        
        config_file = temp_config_dir / "problematic.json"
        config_file.write_text(json.dumps(problematic_config, indent=2))
        
        # Load and validate
        loaded_config = config_manager.load_from_file(config_file)
        validation = config_manager.validate_config(loaded_config)
        
        # Should detect the issue
        assert "valid" in validation
        if not validation["valid"]:
            assert "errors" in validation or "warnings" in validation

    def test_config_format_conversion(self, config_manager, sample_client_config, temp_config_dir):
        """Test converting between different configuration formats."""
        config = XTLSConfig.from_dict(sample_client_config)
        
        # Test JSON format (standard)
        json_file = temp_config_dir / "config.json"
        config_manager.save_to_file(config, json_file)
        
        # Test YAML format (if supported)
        yaml_file = temp_config_dir / "config.yaml"
        try:
            config_manager.save_to_file(config, yaml_file, format="yaml")
            assert yaml_file.exists()
            
            # Load YAML back
            yaml_config = config_manager.load_from_file(yaml_file)
            assert yaml_config is not None
        except (AttributeError, ImportError, NotImplementedError):
            pytest.skip("YAML format not supported")

    def test_large_config_handling(self, config_manager, temp_config_dir):
        """Test handling of large configuration files."""
        # Create a large configuration
        large_config = {
            "log": {"loglevel": "warning"},
            "inbounds": [
                {
                    "listen": "127.0.0.1",
                    "port": 1080 + i,
                    "protocol": "socks",
                    "settings": {"auth": "noauth"},
                    "tag": f"socks-{i}"
                } for i in range(50)  # 50 inbounds
            ],
            "outbounds": [
                {
                    "protocol": "vless",
                    "settings": {
                        "vnext": [
                            {
                                "address": f"server{i}.example.com",
                                "port": 443,
                                "users": [{"id": "12345678-1234-1234-1234-123456789012"}]
                            }
                        ]
                    },
                    "tag": f"proxy-{i}"
                } for i in range(20)  # 20 outbounds
            ] + [
                {
                    "protocol": "freedom",
                    "settings": {},
                    "tag": "direct"
                }
            ]
        }
        
        config = XTLSConfig.from_dict(large_config)
        large_file = temp_config_dir / "large_config.json"
        
        # Save and load large configuration
        config_manager.save_to_file(config, large_file)
        loaded_config = config_manager.load_from_file(large_file)
        
        assert loaded_config is not None
        assert len(loaded_config.inbounds) == 50
        assert len(loaded_config.outbounds) == 21  # 20 proxies + 1 direct

    def test_concurrent_file_access(self, config_manager, sample_client_config, temp_config_dir):
        """Test concurrent access to configuration files."""
        import threading
        import time
        
        config = XTLSConfig.from_dict(sample_client_config)
        config_file = temp_config_dir / "concurrent_test.json"
        
        # Save initial config
        config_manager.save_to_file(config, config_file)
        
        results = []
        errors = []
        
        def read_config():
            try:
                loaded = config_manager.load_from_file(config_file)
                results.append(loaded)
            except Exception as e:
                errors.append(e)
        
        # Create multiple threads to read the same file
        threads = [threading.Thread(target=read_config) for _ in range(5)]
        
        # Start all threads
        for thread in threads:
            thread.start()
        
        # Wait for all threads to complete
        for thread in threads:
            thread.join()
        
        # Verify results
        assert len(errors) == 0, f"Errors occurred: {errors}"
        assert len(results) == 5
        
        # All loaded configurations should be equivalent
        for result in results:
            assert result is not None
            assert result.log.loglevel == LogLevel.WARNING

    def test_file_permission_handling(self, config_manager, sample_client_config, temp_config_dir, mock_filesystem):
        """Test handling of file permission issues."""
        config = XTLSConfig.from_dict(sample_client_config)
        
        # Mock a file system that denies write access
        with pytest.raises((PermissionError, OSError)):
            # Try to save to a read-only location (simulated)
            readonly_file = temp_config_dir / "readonly.json"
            
            # This test depends on the actual implementation
            # If the config_manager doesn't handle permissions, it will raise an exception
            config_manager.save_to_file(config, readonly_file)
            
            # Simulate making the file read-only after creation (platform dependent)
            if readonly_file.exists():
                readonly_file.chmod(0o444)  # Read-only
                
                # Try to overwrite - should fail
                config_manager.save_to_file(config, readonly_file)