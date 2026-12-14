"""Conftest for XTLS module test suite."""

import pytest
import json
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import UUID, uuid4
from typing import Dict, Any

from sdk.xtls import (
    XTLSConfig, XTLSConfigManager, 
    InboundObject, OutboundObject, LogObject,
    RoutingObject, RoutingRuleObject,
    ProtocolType, LogLevel
)


@pytest.fixture
def config_manager():
    """Create an XTLS configuration manager instance."""
    return XTLSConfigManager()


@pytest.fixture
def sample_client_config():
    """Sample client configuration dictionary."""
    return {
        "log": {
            "loglevel": "warning",
            "dnsLog": False
        },
        "routing": {
            "rules": [
                {
                    "type": "field",
                    "ip": ["geoip:private"],
                    "outboundTag": "direct"
                },
                {
                    "type": "field",
                    "network": "tcp,udp",
                    "outboundTag": "proxy"
                }
            ]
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
                                    "flow": "xtls-rprx-vision"
                                }
                            ]
                        }
                    ]
                },
                "streamSettings": {
                    "network": "tcp",
                    "security": "xtls",
                    "xtlsSettings": {
                        "allowInsecure": False,
                        "serverName": "server.example.com"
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


@pytest.fixture
def sample_server_config():
    """Sample server configuration dictionary."""
    return {
        "log": {
            "loglevel": "warning",
            "access": "/var/log/xray/access.log",
            "error": "/var/log/xray/error.log"
        },
        "inbounds": [
            {
                "listen": "0.0.0.0",
                "port": 443,
                "protocol": "vless",
                "settings": {
                    "clients": [
                        {
                            "id": "12345678-1234-1234-1234-123456789012",
                            "flow": "xtls-rprx-vision"
                        }
                    ],
                    "decryption": "none"
                },
                "streamSettings": {
                    "network": "tcp",
                    "security": "xtls",
                    "xtlsSettings": {
                        "certificates": [
                            {
                                "certificateFile": "/etc/ssl/certs/server.crt",
                                "keyFile": "/etc/ssl/private/server.key"
                            }
                        ]
                    }
                },
                "tag": "vless-in"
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


@pytest.fixture
def vmess_config():
    """VMess protocol configuration."""
    return {
        "log": {
            "loglevel": "debug"
        },
        "inbounds": [
            {
                "listen": "::1",
                "port": 1080,
                "protocol": "socks",
                "settings": {
                    "udp": True
                }
            }
        ],
        "outbounds": [
            {
                "protocol": "vmess",
                "settings": {
                    "vnext": [
                        {
                            "address": "example.com",
                            "port": 443,
                            "users": [
                                {
                                    "id": "90e4903e-66a4-45f7-abda-fd5d5ed7f797",
                                    "alterId": 0,
                                    "security": "none"
                                }
                            ]
                        }
                    ]
                },
                "streamSettings": {
                    "network": "tcp",
                    "tcpSettings": {
                        "header": {
                            "request": {
                                "path": ["/vmtc"]
                            },
                            "type": "http"
                        }
                    },
                    "security": "tls",
                    "tlsSettings": {
                        "allowInsecure": False,
                        "fingerprint": "chrome"
                    }
                }
            }
        ]
    }


@pytest.fixture
def trojan_config():
    """Trojan protocol configuration."""
    return {
        "log": {
            "loglevel": "info"
        },
        "inbounds": [
            {
                "listen": "127.0.0.1",
                "port": 1080,
                "protocol": "socks",
                "settings": {
                    "auth": "noauth",
                    "udp": True
                }
            }
        ],
        "outbounds": [
            {
                "protocol": "trojan",
                "settings": {
                    "servers": [
                        {
                            "address": "trojan.example.com",
                            "port": 443,
                            "password": "your_password_here"
                        }
                    ]
                },
                "streamSettings": {
                    "network": "tcp",
                    "security": "tls",
                    "tlsSettings": {
                        "allowInsecure": False,
                        "serverName": "trojan.example.com"
                    }
                }
            }
        ]
    }


@pytest.fixture
def websocket_config():
    """WebSocket transport configuration."""
    return {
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
                }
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
                            "users": [
                                {
                                    "id": "12345678-1234-1234-1234-123456789012"
                                }
                            ]
                        }
                    ]
                },
                "streamSettings": {
                    "network": "ws",
                    "wsSettings": {
                        "path": "/websocket",
                        "headers": {
                            "Host": "ws.example.com"
                        }
                    },
                    "security": "tls",
                    "tlsSettings": {
                        "serverName": "ws.example.com"
                    }
                }
            }
        ]
    }


@pytest.fixture
def grpc_config():
    """gRPC transport configuration."""
    return {
        "log": {
            "loglevel": "info"
        },
        "inbounds": [
            {
                "listen": "127.0.0.1",
                "port": 1080,
                "protocol": "socks",
                "settings": {
                    "auth": "noauth",
                    "udp": True
                }
            }
        ],
        "outbounds": [
            {
                "protocol": "vless",
                "settings": {
                    "vnext": [
                        {
                            "address": "grpc.example.com",
                            "port": 443,
                            "users": [
                                {
                                    "id": "12345678-1234-1234-1234-123456789012"
                                }
                            ]
                        }
                    ]
                },
                "streamSettings": {
                    "network": "grpc",
                    "grpcSettings": {
                        "serviceName": "TunService"
                    },
                    "security": "tls",
                    "tlsSettings": {
                        "serverName": "grpc.example.com"
                    }
                }
            }
        ]
    }


@pytest.fixture
def multi_inbound_config():
    """Configuration with multiple inbound protocols."""
    return {
        "log": {
            "loglevel": "warning",
            "dnsLog": True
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
                "tag": "socks-in",
                "sniffing": {
                    "enabled": True,
                    "destOverride": ["http", "tls"]
                }
            },
            {
                "listen": "127.0.0.1",
                "port": 8080,
                "protocol": "http",
                "settings": {},
                "tag": "http-in"
            },
            {
                "listen": "0.0.0.0",
                "port": 8081,
                "protocol": "dokodemo-door",
                "settings": {
                    "address": "1.1.1.1",
                    "port": 53,
                    "network": "udp"
                },
                "tag": "dns-in"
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


@pytest.fixture
def complex_routing_config():
    """Configuration with complex routing rules."""
    return {
        "log": {
            "loglevel": "info",
            "dnsLog": True
        },
        "dns": {
            "servers": [
                {
                    "address": "1.1.1.1", 
                    "domains": ["geosite:category-ads-all"]
                },
                {
                    "address": "8.8.8.8",
                    "domains": ["geosite:google"]
                },
                "localhost"
            ]
        },
        "routing": {
            "domainStrategy": "IPIfNonMatch",
            "rules": [
                {
                    "type": "field",
                    "domain": ["geosite:category-ads-all"],
                    "outboundTag": "block"
                },
                {
                    "type": "field",
                    "domain": ["geosite:cn"],
                    "outboundTag": "direct"
                },
                {
                    "type": "field",
                    "ip": ["geoip:cn"],
                    "outboundTag": "direct"
                },
                {
                    "type": "field",
                    "ip": ["geoip:private"],
                    "outboundTag": "direct"
                },
                {
                    "type": "field",
                    "protocol": ["bittorrent"],
                    "outboundTag": "direct"
                },
                {
                    "type": "field",
                    "port": "0-65535",
                    "outboundTag": "proxy"
                }
            ]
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
                                    "id": "12345678-1234-1234-1234-123456789012"
                                }
                            ]
                        }
                    ]
                },
                "streamSettings": {
                    "network": "tcp",
                    "security": "tls"
                },
                "tag": "proxy"
            },
            {
                "protocol": "freedom",
                "settings": {},
                "tag": "direct"
            },
            {
                "protocol": "blackhole",
                "settings": {},
                "tag": "block"
            }
        ]
    }


@pytest.fixture
def load_balancer_config():
    """Configuration with load balancing."""
    return {
        "log": {
            "loglevel": "warning"
        },
        "routing": {
            "balancers": [
                {
                    "tag": "proxy-balancer",
                    "selector": ["proxy-1", "proxy-2", "proxy-3"],
                    "strategy": {
                        "type": "random"
                    }
                }
            ],
            "rules": [
                {
                    "type": "field",
                    "network": "tcp,udp",
                    "balancerTag": "proxy-balancer"
                }
            ]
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
                            "address": "server1.example.com",
                            "port": 443,
                            "users": [
                                {
                                    "id": "12345678-1234-1234-1234-123456789012"
                                }
                            ]
                        }
                    ]
                },
                "streamSettings": {
                    "network": "tcp",
                    "security": "tls"
                },
                "tag": "proxy-1"
            },
            {
                "protocol": "vless",
                "settings": {
                    "vnext": [
                        {
                            "address": "server2.example.com",
                            "port": 443,
                            "users": [
                                {
                                    "id": "12345678-1234-1234-1234-123456789012"
                                }
                            ]
                        }
                    ]
                },
                "streamSettings": {
                    "network": "tcp",
                    "security": "tls"
                },
                "tag": "proxy-2"
            },
            {
                "protocol": "vmess",
                "settings": {
                    "vnext": [
                        {
                            "address": "server3.example.com",
                            "port": 443,
                            "users": [
                                {
                                    "id": "90e4903e-66a4-45f7-abda-fd5d5ed7f797",
                                    "alterId": 0
                                }
                            ]
                        }
                    ]
                },
                "streamSettings": {
                    "network": "ws",
                    "wsSettings": {
                        "path": "/websocket"
                    },
                    "security": "tls"
                },
                "tag": "proxy-3"
            },
            {
                "protocol": "freedom",
                "settings": {},
                "tag": "direct"
            }
        ]
    }


@pytest.fixture
def mux_config():
    """Configuration with multiplexing enabled."""
    return {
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
                "protocol": "vmess",
                "settings": {
                    "vnext": [
                        {
                            "address": "server.example.com",
                            "port": 443,
                            "users": [
                                {
                                    "id": "90e4903e-66a4-45f7-abda-fd5d5ed7f797",
                                    "alterId": 0
                                }
                            ]
                        }
                    ]
                },
                "streamSettings": {
                    "network": "tcp",
                    "security": "tls"
                },
                "mux": {
                    "enabled": True,
                    "concurrency": 16,
                    "xudpConcurrency": 8,
                    "xudpProxyUDP443": "reject"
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


@pytest.fixture
def fakedns_config():
    """Configuration with FakeDNS enabled."""
    return {
        "log": {
            "loglevel": "info"
        },
        "dns": {
            "servers": [
                "fakedns",
                {
                    "address": "1.1.1.1",
                    "domains": ["geosite:geolocation-!cn"]
                },
                {
                    "address": "114.114.114.114",
                    "domains": ["geosite:cn"]
                }
            ]
        },
        "fakedns": {
            "ipPool": "198.18.0.0/15",
            "poolSize": 10000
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
                "tag": "socks-in",
                "sniffing": {
                    "enabled": True,
                    "destOverride": ["fakedns"]
                }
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
                                    "id": "12345678-1234-1234-1234-123456789012"
                                }
                            ]
                        }
                    ]
                },
                "streamSettings": {
                    "network": "tcp",
                    "security": "tls"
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


@pytest.fixture
def observatory_config():
    """Configuration with observatory monitoring."""
    return {
        "log": {
            "loglevel": "info"
        },
        "observatory": {
            "subjectSelector": ["proxy-1", "proxy-2"],
            "probeURL": "https://api.v2fly.org/checkConnection.php",
            "probeInterval": "1m",
            "enableConcurrency": True
        },
        "burstObservatory": {
            "subjectSelector": ["proxy-1", "proxy-2"],
            "pingConfig": {
                "connectivity": "https://connectivitycheck.gstatic.com/generate_204",
                "interval": "10m",
                "sampling": 3,
                "timeout": "30s"
            }
        },
        "routing": {
            "balancers": [
                {
                    "tag": "proxy-balancer",
                    "selector": ["proxy-1", "proxy-2"],
                    "strategy": {
                        "type": "leastPing"
                    }
                }
            ],
            "rules": [
                {
                    "type": "field",
                    "network": "tcp,udp",
                    "balancerTag": "proxy-balancer"
                }
            ]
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
                            "address": "server1.example.com",
                            "port": 443,
                            "users": [
                                {
                                    "id": "12345678-1234-1234-1234-123456789012"
                                }
                            ]
                        }
                    ]
                },
                "streamSettings": {
                    "network": "tcp",
                    "security": "tls"
                },
                "tag": "proxy-1"
            },
            {
                "protocol": "vless",
                "settings": {
                    "vnext": [
                        {
                            "address": "server2.example.com",
                            "port": 443,
                            "users": [
                                {
                                    "id": "12345678-1234-1234-1234-123456789012"
                                }
                            ]
                        }
                    ]
                },
                "streamSettings": {
                    "network": "tcp",
                    "security": "tls"
                },
                "tag": "proxy-2"
            },
            {
                "protocol": "freedom",
                "settings": {},
                "tag": "direct"
            }
        ]
    }


@pytest.fixture
def test_user_id():
    """Test user UUID for XTLS tests."""
    return uuid4()


@pytest.fixture 
def sample_uuids():
    """Common UUIDs used in XTLS configurations."""
    return {
        'vless_user': "12345678-1234-1234-1234-123456789012",
        'vmess_user': "90e4903e-66a4-45f7-abda-fd5d5ed7f797",
        'test_client': str(uuid4()),
        'test_server': str(uuid4())
    }


@pytest.fixture
def temp_config_dir(tmp_path):
    """Temporary directory for configuration file tests."""
    config_dir = tmp_path / "xtls_configs"
    config_dir.mkdir()
    return config_dir


@pytest.fixture
def sample_cert_paths(temp_config_dir):
    """Sample certificate file paths for TLS testing."""
    cert_dir = temp_config_dir / "certs"
    cert_dir.mkdir()
    
    # Create dummy cert files
    cert_file = cert_dir / "server.crt"
    key_file = cert_dir / "server.key"
    ca_file = cert_dir / "ca.crt"
    
    cert_file.write_text("-----BEGIN CERTIFICATE-----\nDUMMY CERT\n-----END CERTIFICATE-----")
    key_file.write_text("-----BEGIN PRIVATE KEY-----\nDUMMY KEY\n-----END PRIVATE KEY-----")
    ca_file.write_text("-----BEGIN CERTIFICATE-----\nDUMMY CA\n-----END CERTIFICATE-----")
    
    return {
        'cert_file': str(cert_file),
        'key_file': str(key_file),
        'ca_file': str(ca_file)
    }


class MockFileSystem:
    """Mock file system for testing file operations."""
    
    def __init__(self):
        self.files = {}
        self.read_calls = []
        self.write_calls = []
    
    def read_file(self, path):
        """Mock file reading."""
        self.read_calls.append(path)
        if path in self.files:
            return self.files[path]
        raise FileNotFoundError(f"Mock file not found: {path}")
    
    def write_file(self, path, content):
        """Mock file writing."""
        self.write_calls.append((path, content))
        self.files[path] = content
    
    def file_exists(self, path):
        """Mock file existence check."""
        return path in self.files


@pytest.fixture
def mock_filesystem():
    """Mock filesystem for file operation tests."""
    return MockFileSystem()


# Auto-use fixtures for all tests
@pytest.fixture(autouse=True)
def setup_logging_mocks():
    """Automatically mock logging for all tests."""
    with patch('logging.getLogger') as mock_logger:
        mock_logger_instance = MagicMock()
        mock_logger.return_value = mock_logger_instance
        yield mock_logger_instance


@pytest.fixture(autouse=True)
def setup_path_mocks():
    """Automatically mock path operations for all tests."""
    with patch('pathlib.Path.exists') as mock_exists, \
         patch('pathlib.Path.is_file') as mock_is_file, \
         patch('pathlib.Path.is_dir') as mock_is_dir:
        
        # Configure mocks to return True by default for testing
        mock_exists.return_value = True
        mock_is_file.return_value = True
        mock_is_dir.return_value = True
        
        yield {
            'exists': mock_exists,
            'is_file': mock_is_file,
            'is_dir': mock_is_dir
        }


@pytest.fixture(autouse=True)
def setup_json_mocks():
    """Automatically mock JSON operations for all tests."""
    original_loads = json.loads
    original_dumps = json.dumps
    
    # Keep original functionality but allow intercepting if needed
    yield {
        'loads': original_loads,
        'dumps': original_dumps
    }