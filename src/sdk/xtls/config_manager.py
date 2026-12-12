"""
XTLS Configuration utilities and helpers.
"""

import json
from pathlib import Path
from typing import Union, Dict, Any, Optional
from .models import XTLSConfig


class XTLSConfigManager:
    """
    Manager class for XTLS configurations.
    
    Provides utilities for creating, validating, and managing XTLS configurations.
    """
    
    def __init__(self):
        self._templates: Dict[str, Dict[str, Any]] = {}
    
    def load_from_file(self, file_path: Union[str, Path]) -> XTLSConfig:
        """Load XTLS configuration from JSON or YAML file."""
        path = Path(file_path)
        if not path.exists():
            raise FileNotFoundError(f"Configuration file not found: {path}")
        
        # Determine format based on file extension
        file_extension = path.suffix.lower()
        
        if file_extension in ['.json', '.jsonc']:
            with open(path, 'r', encoding='utf-8') as f:
                data = json.load(f)
        elif file_extension in ['.yaml', '.yml']:
            try:
                import yaml
                with open(path, 'r', encoding='utf-8') as f:
                    data = yaml.safe_load(f)
            except ImportError:
                raise NotImplementedError("YAML format requires PyYAML: pip install pyyaml")
        else:
            # Default to JSON parsing for unknown extensions
            with open(path, 'r', encoding='utf-8') as f:
                data = json.load(f)
        
        return XTLSConfig.from_dict(data)
    
    def save_to_file(self, config: XTLSConfig, file_path: Union[str, Path], indent: int = 2, format: str = "json") -> None:
        """Save XTLS configuration to file."""
        path = Path(file_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        
        if format.lower() == "json":
            with open(path, 'w', encoding='utf-8') as f:
                f.write(config.to_json(indent=indent))
        elif format.lower() == "yaml":
            try:
                import yaml
                config_dict = config.to_dict()
                with open(path, 'w', encoding='utf-8') as f:
                    yaml.dump(config_dict, f, default_flow_style=False, indent=2)
            except ImportError:
                raise NotImplementedError("YAML format requires PyYAML: pip install pyyaml")
        else:
            raise ValueError(f"Unsupported format: {format}. Supported formats: json, yaml")
    
    def validate_config(self, config: XTLSConfig) -> Dict[str, Any]:
        """
        Validate XTLS configuration and return validation results.
        
        Returns:
            Dict with validation results including errors and warnings.
        """
        results = {
            "valid": True,
            "errors": [],
            "warnings": [],
            "info": {}
        }
        
        # Check basic requirements
        if not config.outbounds:
            results["warnings"].append("Configuration has no outbounds - may not be functional")
        elif len(config.outbounds) == 0:
            results["warnings"].append("Configuration has empty outbounds list - may not be functional")
        
        # Check tag uniqueness across inbounds and outbounds
        all_tags = []
        
        if config.inbounds:
            for i, inbound in enumerate(config.inbounds):
                if inbound.tag:
                    if inbound.tag in all_tags:
                        results["errors"].append(f"Duplicate tag '{inbound.tag}' in inbound {i}")
                        results["valid"] = False
                    all_tags.append(inbound.tag)
        
        if config.outbounds:
            for i, outbound in enumerate(config.outbounds):
                if outbound.tag:
                    if outbound.tag in all_tags:
                        results["errors"].append(f"Duplicate tag '{outbound.tag}' in outbound {i}")
                        results["valid"] = False
                    all_tags.append(outbound.tag)
        
        # Check routing rule references
        if config.routing and config.routing.rules:
            for i, rule in enumerate(config.routing.rules):
                if rule.outbound_tag and rule.outbound_tag not in all_tags:
                    results["warnings"].append(f"Routing rule {i} references unknown outbound tag: {rule.outbound_tag}")
                
                if rule.inbound_tag:
                    for tag in rule.inbound_tag:
                        if tag not in all_tags:
                            results["warnings"].append(f"Routing rule {i} references unknown inbound tag: {tag}")
        
        # Add configuration type info
        results["info"]["type"] = "unknown"
        if config.is_client_config():
            results["info"]["type"] = "client"
        elif config.is_server_config():
            results["info"]["type"] = "server"
        
        results["info"]["inbound_count"] = len(config.inbounds) if config.inbounds else 0
        results["info"]["outbound_count"] = len(config.outbounds) if config.outbounds else 0
        
        return results
    
    def create_client_template(
        self,
        local_port: int = 1080,
        server_address: str = "example.com",
        server_port: int = 443,
        protocol: str = "vless",
        user_id: Optional[str] = None
    ) -> XTLSConfig:
        """Create a basic client configuration template."""
        from .models import InboundObject, OutboundObject, LogObject
        from .models.base import ProtocolType
        
        # Default user ID if not provided
        if not user_id:
            import uuid
            user_id = str(uuid.uuid4())
        
        # SOCKS inbound for local proxy
        inbound = InboundObject(
            listen="127.0.0.1",
            port=local_port,
            protocol=ProtocolType.SOCKS,
            tag="socks-in",
            settings={
                "auth": "noauth",
                "udp": True
            }
        )
        
        # Proxy outbound to server
        outbound_settings = {}
        if protocol == "vless":
            outbound_settings = {
                "vnext": [{
                    "address": server_address,
                    "port": server_port,
                    "users": [{
                        "id": user_id,
                        "flow": "xtls-rprx-vision"
                    }]
                }]
            }
        elif protocol == "vmess":
            outbound_settings = {
                "vnext": [{
                    "address": server_address,
                    "port": server_port,
                    "users": [{
                        "id": user_id,
                        "security": "auto"
                    }]
                }]
            }
        
        outbound = OutboundObject(
            protocol=ProtocolType(protocol),
            tag="proxy",
            settings=outbound_settings,
            stream_settings={
                "network": "tcp",
                "security": "tls",
                "tlsSettings": {
                    "serverName": server_address,
                    "allowInsecure": False
                }
            }
        )
        
        # Direct outbound for direct connections
        direct_outbound = OutboundObject(
            protocol=ProtocolType.FREEDOM,
            tag="direct",
            settings={}
        )
        
        # Basic logging
        log = LogObject(
            loglevel="warning"
        )
        
        return XTLSConfig(
            log=log,
            inbounds=[inbound],
            outbounds=[outbound, direct_outbound]
        )
    
    def create_server_template(
        self,
        listen_port: int = 443,
        protocol: str = "vless",
        user_id: Optional[str] = None,
        certificate_file: Optional[str] = None,
        key_file: Optional[str] = None
    ) -> XTLSConfig:
        """Create a basic server configuration template."""
        from .models import InboundObject, OutboundObject, LogObject
        from .models.base import ProtocolType
        
        # Default user ID if not provided
        if not user_id:
            import uuid
            user_id = str(uuid.uuid4())
        
        # Proxy inbound
        inbound_settings = {}
        if protocol == "vless":
            inbound_settings = {
                "clients": [{
                    "id": user_id,
                    "flow": "xtls-rprx-vision"
                }],
                "decryption": "none"
            }
        elif protocol == "vmess":
            inbound_settings = {
                "clients": [{
                    "id": user_id
                }]
            }
        
        stream_settings = {
            "network": "tcp",
            "security": "tls" if certificate_file and key_file else "none"
        }
        
        if certificate_file and key_file:
            stream_settings["tlsSettings"] = {
                "certificates": [{
                    "certificateFile": certificate_file,
                    "keyFile": key_file
                }]
            }
        
        inbound = InboundObject(
            listen="0.0.0.0",
            port=listen_port,
            protocol=ProtocolType(protocol),
            tag="proxy-in",
            settings=inbound_settings,
            stream_settings=stream_settings
        )
        
        # Direct outbound for forwarding traffic
        outbound = OutboundObject(
            protocol=ProtocolType.FREEDOM,
            tag="direct",
            settings={}
        )
        
        # Basic logging
        log = LogObject(
            loglevel="warning"
        )
        
        return XTLSConfig(
            log=log,
            inbounds=[inbound],
            outbounds=[outbound]
        )
    
    def merge_configs(self, base: XTLSConfig, overlay: XTLSConfig) -> XTLSConfig:
        """
        Merge two configurations, with overlay taking precedence.
        
        This is useful for applying configuration overrides or patches.
        """
        base_dict = base.to_dict()
        overlay_dict = overlay.to_dict()
        
        # Deep merge dictionaries
        def deep_merge(base_dict: Dict, overlay_dict: Dict) -> Dict:
            result = base_dict.copy()
            for key, value in overlay_dict.items():
                if key in result and isinstance(result[key], dict) and isinstance(value, dict):
                    result[key] = deep_merge(result[key], value)
                elif key in result and isinstance(result[key], list) and isinstance(value, list):
                    # For certain arrays like inbounds/outbounds, we want to merge them
                    if key in ['inbounds', 'outbounds']:
                        # Combine lists but avoid duplicates based on tag
                        existing_tags = {item.get('tag') for item in result[key] if isinstance(item, dict) and item.get('tag')}
                        merged_list = result[key].copy()
                        for item in value:
                            if isinstance(item, dict) and item.get('tag'):
                                if item.get('tag') not in existing_tags:
                                    merged_list.append(item)
                                # Replace existing item with same tag
                                else:
                                    for i, existing_item in enumerate(merged_list):
                                        if isinstance(existing_item, dict) and existing_item.get('tag') == item.get('tag'):
                                            merged_list[i] = item
                                            break
                            else:
                                merged_list.append(item)
                        result[key] = merged_list
                    else:
                        # For other arrays, replace
                        result[key] = value
                else:
                    result[key] = value
            return result
        
        merged = deep_merge(base_dict, overlay_dict)
        return XTLSConfig.model_validate(merged)
    
    def create_backup(self, config_file_path: Union[str, Path]) -> Path:
        """
        Create a backup of the configuration file.
        
        Args:
            config_file_path: Path to the original configuration file
            
        Returns:
            Path to the created backup file
        """
        import shutil
        from datetime import datetime
        
        original_path = Path(config_file_path)
        if not original_path.exists():
            raise FileNotFoundError(f"Configuration file not found: {original_path}")
        
        # Generate backup filename with timestamp
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        backup_path = original_path.with_name(f"{original_path.stem}_backup_{timestamp}{original_path.suffix}")
        
        # Copy the file
        shutil.copy2(original_path, backup_path)
        
        return backup_path
