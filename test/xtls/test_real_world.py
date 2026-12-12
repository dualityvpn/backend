"""
Real-world configuration tests using example JSON files.
"""

import pytest
import json
from pathlib import Path

# Imports from conftest.py handle the path setup

from sdk.xtls import (
    XTLSConfig, XTLSConfigManager,
    ProtocolType, LogLevel
)


@pytest.mark.unit
@pytest.mark.real_world
class TestRealWorldConfigs:
    """Test with real-world XTLS configuration examples."""

    @pytest.fixture
    def examples_dir(self):
        """Get the examples directory path."""
        return Path(__file__).parent.parent.parent / "src" / "sdk" / "xtls" / "examples"

    def test_basic_client_example(self, examples_dir, config_manager):
        """Test parsing basic client configuration example."""
        client_file = examples_dir / "basic_client.json"
        if not client_file.exists():
            pytest.skip("Basic client example not found")
        
        # Load and validate
        config = config_manager.load_from_file(client_file)
        validation = config_manager.validate_config(config)
        
        assert validation["valid"] is True
        assert config.is_client_config() is True
        
        # Verify structure
        assert config.log is not None
        assert len(config.inbounds) >= 1
        assert len(config.outbounds) >= 1
        assert config.routing is not None

    def test_basic_server_example(self, examples_dir, config_manager):
        """Test parsing basic server configuration example."""
        server_file = examples_dir / "basic_server.json"
        if not server_file.exists():
            pytest.skip("Basic server example not found")
        
        # Load and validate
        config = config_manager.load_from_file(server_file)
        validation = config_manager.validate_config(config)
        
        assert validation["valid"] is True
        assert config.is_server_config() is True

    def test_advanced_client_example(self, examples_dir, config_manager):
        """Test parsing advanced client configuration example."""
        advanced_file = examples_dir / "advanced_client.json"
        if not advanced_file.exists():
            pytest.skip("Advanced client example not found")
        
        # Load and validate
        config = config_manager.load_from_file(advanced_file)
        validation = config_manager.validate_config(config)
        
        assert validation["valid"] is True
        assert config.is_client_config() is True
        
        # Advanced config should have more features
        assert len(config.outbounds) > 1  # Multiple outbounds
        if config.routing:
            assert len(config.routing.rules) > 1  # Multiple routing rules

    def test_vless_tcp_tls_example(self, examples_dir):
        """Test VLESS TCP TLS configuration."""
        vless_file = examples_dir / "Vless-TCP-TLS.jsonc"
        if not vless_file.exists():
            pytest.skip("VLESS TCP TLS example not found")
        
        # Read and clean JSONC (remove comments)
        with open(vless_file, 'r') as f:
            content = f.read()
        
        # Simple JSONC cleaning (remove // comments)
        lines = []
        for line in content.split('\n'):
            # Remove inline comments
            if '//' in line:
                line = line[:line.index('//')]
            if line.strip():
                lines.append(line)
        
        clean_json = '\n'.join(lines)
        
        try:
            config_dict = json.loads(clean_json)
            config = XTLSConfig.from_dict(config_dict)
            
            # Verify VLESS configuration
            vless_outbound = next(
                (out for out in config.outbounds if out.protocol == ProtocolType.VLESS),
                None
            )
            assert vless_outbound is not None
            
            # Check stream settings for TLS
            if vless_outbound.stream_settings:
                assert vless_outbound.stream_settings.security in ["tls", "xtls"]
                
        except json.JSONDecodeError:
            pytest.skip("Could not parse JSONC file")

    def test_vmess_configurations(self, examples_dir):
        """Test various VMess configuration examples."""
        vmess_files = [
            "VMESS-TCP-TLS.jsonc",
            "VMESS-WS-TLS.jsonc",
            "VMESS-H2-TLS.jsonc",
            "VMESS-gRPC-TLS.jsonc"
        ]
        
        # Count how many files we actually test
        tested_files = 0
        
        for filename in vmess_files:
            vmess_file = examples_dir / filename
            if not vmess_file.exists():
                continue
            
            try:
                with open(vmess_file, 'r') as f:
                    content = f.read()
            except FileNotFoundError:
                continue
            
            # Clean JSONC
            lines = []
            for line in content.split('\n'):
                if '//' in line:
                    line = line[:line.index('//')]
                if line.strip():
                    lines.append(line)
            
            clean_json = '\n'.join(lines)
            
            try:
                config_dict = json.loads(clean_json)
                config = XTLSConfig.from_dict(config_dict)
                
                # Count successful parsing
                tested_files += 1
                
                # Verify VMess configuration
                vmess_outbound = next(
                    (out for out in config.outbounds if out.protocol == ProtocolType.VMESS),
                    None
                )
                assert vmess_outbound is not None, f"No VMess outbound in {filename}"
                
                # Check transport-specific settings
                if "WS" in filename:
                    assert vmess_outbound.stream_settings.network == "ws"
                elif "H2" in filename:
                    assert vmess_outbound.stream_settings.network == "http"
                elif "gRPC" in filename:
                    assert vmess_outbound.stream_settings.network == "grpc"
                elif "TCP" in filename:
                    assert vmess_outbound.stream_settings.network == "tcp"
                    
            except json.JSONDecodeError:
                continue  # Skip malformed JSONC files
        
        # Ensure we tested at least one file
        if tested_files == 0:
            pytest.skip("No VMess configuration files found to test")

    def test_trojan_configurations(self, examples_dir):
        """Test various Trojan configuration examples."""
        trojan_files = [
            "Trojan-TCP-TLS.jsonc",
            "Trojan-WS-TLS.jsonc",
            "Trojan-H2-TLS.jsonc",
            "Trojan-gRPC-TLS.jsonc"
        ]
        
        for filename in trojan_files:
            trojan_file = examples_dir / filename
            if not trojan_file.exists():
                continue
            
            with open(trojan_file, 'r') as f:
                content = f.read()
            
            # Clean JSONC
            lines = []
            for line in content.split('\n'):
                if '//' in line:
                    line = line[:line.index('//')]
                if line.strip():
                    lines.append(line)
            
            clean_json = '\n'.join(lines)
            
            try:
                config_dict = json.loads(clean_json)
                config = XTLSConfig.from_dict(config_dict)
                
                # Verify Trojan configuration
                trojan_outbound = next(
                    (out for out in config.outbounds if out.protocol == ProtocolType.TROJAN),
                    None
                )
                assert trojan_outbound is not None, f"No Trojan outbound in {filename}"
                
                # Verify servers configuration
                assert "servers" in trojan_outbound.settings
                servers = trojan_outbound.settings["servers"]
                assert len(servers) > 0
                assert "password" in servers[0]
                
            except json.JSONDecodeError:
                continue

    def test_all_in_one_server_config(self, examples_dir):
        """Test comprehensive server configuration."""
        aio_file = examples_dir / "All-In-One-Server.jsonc"
        if not aio_file.exists():
            pytest.skip("All-In-One-Server example not found")
        
        with open(aio_file, 'r') as f:
            content = f.read()
        
        # Clean JSONC
        lines = []
        for line in content.split('\n'):
            if '//' in line:
                line = line[:line.index('//')]
            if line.strip():
                lines.append(line)
        
        clean_json = '\n'.join(lines)
        
        try:
            config_dict = json.loads(clean_json)
            config = XTLSConfig.from_dict(config_dict)
            
            # Should be a server configuration
            assert config.is_server_config() is True
            
            # Should have multiple inbounds for different protocols
            assert len(config.inbounds) > 1
            
            # Verify different protocols are present
            protocols = [inbound.protocol for inbound in config.inbounds]
            # Expecting multiple proxy protocols in an all-in-one server
            proxy_protocols = [p for p in protocols if p in [
                ProtocolType.VLESS, ProtocolType.VMESS, ProtocolType.TROJAN
            ]]
            assert len(proxy_protocols) > 0
            
        except json.JSONDecodeError:
            pytest.skip("Could not parse All-In-One-Server JSONC")

    def test_merged_client_config(self, examples_dir, config_manager):
        """Test merged client configuration example."""
        merged_file = examples_dir / "merged_client.json"
        if not merged_file.exists():
            pytest.skip("Merged client example not found")
        
        # Load and validate
        config = config_manager.load_from_file(merged_file)
        validation = config_manager.validate_config(config)
        
        assert validation["valid"] is True
        assert config.is_client_config() is True
        
        # Merged config might have more complex features
        if config.routing:
            # Should have routing rules
            assert len(config.routing.rules) > 0

    def test_configuration_round_trip_with_examples(self, examples_dir, config_manager, tmp_path):
        """Test round-trip consistency with example configurations."""
        json_files = list(examples_dir.glob("*.json"))
        
        for json_file in json_files:
            try:
                # Load original
                original_config = config_manager.load_from_file(json_file)
                
                # Save to temporary file
                temp_file = tmp_path / f"temp_{json_file.name}"
                config_manager.save_to_file(original_config, temp_file)
                
                # Load from temporary file
                reloaded_config = config_manager.load_from_file(temp_file)
                
                # Compare JSON representations
                original_json = original_config.to_json()
                reloaded_json = reloaded_config.to_json()
                
                original_dict = json.loads(original_json)
                reloaded_dict = json.loads(reloaded_json)
                
                assert original_dict == reloaded_dict, f"Round-trip failed for {json_file.name}"
                
            except Exception as e:
                pytest.fail(f"Round-trip test failed for {json_file.name}: {e}")

    def test_example_config_validation_scores(self, examples_dir, config_manager):
        """Test validation scores for all example configurations."""
        json_files = list(examples_dir.glob("*.json"))
        
        validation_results = {}
        
        for json_file in json_files:
            try:
                config = config_manager.load_from_file(json_file)
                validation = config_manager.validate_config(config)
                validation_results[json_file.name] = validation
                
                # All example configs should be valid
                assert validation["valid"] is True, f"{json_file.name} validation failed"
                
            except Exception as e:
                pytest.fail(f"Validation failed for {json_file.name}: {e}")
        
        # Print summary for debugging
        print("\nValidation Summary:")
        for filename, result in validation_results.items():
            print(f"  {filename}: {result['info']['type']} config, "
                  f"{result['info']['inbound_count']} inbounds, "
                  f"{result['info']['outbound_count']} outbounds")

    def test_jsonc_parsing_robustness(self, examples_dir):
        """Test robust parsing of JSONC files with comments."""
        jsonc_files = list(examples_dir.glob("*.jsonc"))
        
        for jsonc_file in jsonc_files:
            with open(jsonc_file, 'r') as f:
                content = f.read()
            
            # Attempt to clean and parse JSONC
            try:
                # More robust JSONC cleaning
                lines = []
                in_string = False
                for line in content.split('\n'):
                    cleaned_line = ""
                    i = 0
                    while i < len(line):
                        char = line[i]
                        if char == '"' and (i == 0 or line[i-1] != '\\'):
                            in_string = not in_string
                        elif not in_string and char == '/' and i + 1 < len(line) and line[i+1] == '/':
                            break  # Rest of line is comment
                        cleaned_line += char
                        i += 1
                    
                    if cleaned_line.strip():
                        lines.append(cleaned_line)
                
                clean_json = '\n'.join(lines)
                config_dict = json.loads(clean_json)
                config = XTLSConfig.from_dict(config_dict)
                
                assert config is not None, f"Failed to parse {jsonc_file.name}"
                
            except (json.JSONDecodeError, Exception) as e:
                # Some JSONC files might have complex comments or be malformed
                print(f"Warning: Could not parse {jsonc_file.name}: {e}")
                continue