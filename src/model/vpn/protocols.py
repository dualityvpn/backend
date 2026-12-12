from enum import Enum


class VPNProtocol(Enum):
    direct: str = "direct"
    drop: str = "drop"

    wireguard: str = "wireguard"
    vmess: str = "vmess"
    shadowsocks: str = "shadowsocks"

    trojan: str = "trojan"
    tls: str = "tls"
    ws: str = "ws"
    chain: str = "chain"
    failover: str = "failover"  # noqa

    # FIXME: VPNBackend(Enum):
    outline: str = "outline"
    xray_duality: str = "xray_duality"
