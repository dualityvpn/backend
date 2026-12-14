"""
Tests for `ip_address` in the v3 config: the IPv4 address of the server next to its host name.

Asserts that:
- an outbound the client dials itself carries the IPv4 address of its server (the exit server
  without a bridge, the bridge with one);
- an outbound carried through a bridge carries none: the bridge reaches it;
- `address`, the TLS `serverName` and the WebSocket host stay the host name;
- without addresses (the subscription formats) the server entry is byte-identical to the one
  served before the field existed.
"""

import json
import uuid
from ipaddress import IPv4Address
from uuid import UUID

import pytest

from usecases.api.vpn.v3.get_config.usecase import VPNGetVPNConfigV3UseCase, RegionConfig
from model.vpn.access import (
    VPNAUserAccess, ServerAccess, VPNXrayDualityClientConfig,
    TLSRouteConfig, WSRouteConfig, VPNTrojanClientConfig
)
from model.vpn.protocols import VPNProtocol
from model.vpn.server import VPNServer, VPNXRAYDualityNodeManagement, VPNXrayDualityTrojanMode
from sdk.xtls.models import OutboundObject

EXIT_IP = IPv4Address("203.0.113.10")
BRIDGE_IP = IPv4Address("198.51.100.20")


def make_access(host: str) -> VPNAUserAccess:
    inner_uuid = uuid.uuid4()
    return VPNAUserAccess(
        user_id=uuid.uuid4(),
        server_id=uuid.uuid4(),
        is_active=True,
        server=ServerAccess(
            protocol=VPNProtocol.xray_duality,
            settings=VPNXrayDualityClientConfig(
                user_id=inner_uuid,
                direct_domain=host,
                cdn_domain=f"cdn.{host}",
                tls_route=TLSRouteConfig(server_name=host, insecure=False, alpn=["http/1.1"]),
                ws_route=WSRouteConfig(path="/ws"),
                trojan=VPNTrojanClientConfig(address=host, port=443, password=str(inner_uuid)),
            ),
        ),
    )


def make_region(
        exit_access: VPNAUserAccess,
        bridge_access: VPNAUserAccess | None,
        server_ip_addresses: dict[UUID, IPv4Address],
) -> RegionConfig:
    return RegionConfig(
        country_code="DE",
        egress_access=[exit_access],
        bridge_access=[bridge_access] if bridge_access else [],
        direct_prefix="straight_de_",
        proxy_prefix="proxied_de_",
        main_balancer_tag="main_balancer",
        fallback_balancer_tag="fallback_balancer",
        server_ip_addresses=server_ip_addresses,
    )


def legacy_server_entry(access: VPNAUserAccess) -> dict:
    """The server entry exactly as `create_outbound_xray` built it before `ip_address`."""
    config = access.server.settings
    return {
        "address": config.trojan.address,
        "port": config.trojan.port,
        "password": config.trojan.password,
        "email": str(config.user_id),
    }


def trojan_outbounds(outbounds: list[OutboundObject], prefix: str) -> list[OutboundObject]:
    return [o for o in outbounds if o.tag and o.tag.startswith(prefix)]


def server_entry(outbound: OutboundObject) -> dict:
    return outbound.settings["servers"][0]


@pytest.fixture
def use_case() -> VPNGetVPNConfigV3UseCase:
    return VPNGetVPNConfigV3UseCase()


@pytest.mark.unit
class TestServerIpAddress:

    def test_direct_outbound_carries_exit_server_ip(self, use_case):
        exit_access = make_access("de-01.example.com")
        region = make_region(exit_access, None, {exit_access.server_id: EXIT_IP})
        config, _ = use_case.create_xray_config_multi_region(main_region=region, additional_regions={})

        [direct] = trojan_outbounds(config.outbounds, "straight_de_")
        entry = server_entry(direct)
        assert entry["ip_address"] == "203.0.113.10"
        assert entry["address"] == "de-01.example.com"
        assert direct.stream_settings.tls_settings.server_name == "de-01.example.com"
        assert direct.stream_settings.ws_settings.host == "de-01.example.com"
        assert direct.stream_settings.ws_settings.headers["Host"] == "de-01.example.com"

    def test_bridge_carries_bridge_ip_and_proxied_carries_none(self, use_case):
        exit_access = make_access("de-01.example.com")
        bridge_access = make_access("br-01.example.com")
        region = make_region(
            exit_access,
            bridge_access,
            {exit_access.server_id: EXIT_IP, bridge_access.server_id: BRIDGE_IP},
        )
        config, _ = use_case.create_xray_config_multi_region(main_region=region, additional_regions={})

        [bridge] = trojan_outbounds(config.outbounds, "bridge_de_")
        assert server_entry(bridge)["ip_address"] == "198.51.100.20"
        assert server_entry(bridge)["address"] == "br-01.example.com"
        assert bridge.proxy_settings is None

        [proxied] = trojan_outbounds(config.outbounds, "proxied_de_")
        assert proxied.proxy_settings.tag == bridge.tag
        assert "ip_address" not in server_entry(proxied)
        assert server_entry(proxied) == legacy_server_entry(exit_access)
        assert not trojan_outbounds(config.outbounds, "straight_de_")

    def test_existing_fields_unchanged_next_to_ip(self, use_case):
        exit_access = make_access("de-01.example.com")
        region = make_region(exit_access, None, {exit_access.server_id: EXIT_IP})
        config, _ = use_case.create_xray_config_multi_region(main_region=region, additional_regions={})

        entry = dict(server_entry(trojan_outbounds(config.outbounds, "straight_de_")[0]))
        assert entry.pop("ip_address") == "203.0.113.10"
        legacy = legacy_server_entry(exit_access)
        assert json.dumps(entry) == json.dumps(legacy)

    def test_without_addresses_entry_is_byte_identical(self, use_case):
        """The subscription formats pass no addresses: their configs do not change."""
        exit_access = make_access("de-01.example.com")
        bridge_access = make_access("br-01.example.com")
        region = make_region(exit_access, bridge_access, {})
        config, _ = use_case.create_xray_config_multi_region(main_region=region, additional_regions={})

        for prefix, access in (("bridge_de_", bridge_access), ("proxied_de_", exit_access)):
            [outbound] = trojan_outbounds(config.outbounds, prefix)
            assert json.dumps(server_entry(outbound)) == json.dumps(legacy_server_entry(access))

    def test_response_json_carries_ip_as_string(self, use_case):
        exit_access = make_access("de-01.example.com")
        region = make_region(exit_access, None, {exit_access.server_id: EXIT_IP})
        config, _ = use_case.create_xray_config_multi_region(main_region=region, additional_regions={})

        served = json.loads(config.model_dump_json(by_alias=True))
        [direct] = [o for o in served["outbounds"] if o.get("tag", "").startswith("straight_de_")]
        assert direct["settings"]["servers"][0]["ip_address"] == "203.0.113.10"
        assert direct["streamSettings"]["tlsSettings"]["serverName"] == "de-01.example.com"

    def test_server_ip_addresses_by_server_id(self):
        server = VPNServer(
            uuid=uuid.uuid4(),
            protocol=VPNProtocol.xray_duality,
            server=VPNXRAYDualityNodeManagement(
                server_id=uuid.uuid4(),
                address=EXIT_IP,
                domain_name="de-01.example.com",
                cdn_domain_name="cdn.de-01.example.com",
                user="admin",
                password="example-password",
                mode=VPNXrayDualityTrojanMode(ws_path="/ws"),
            ),
        )
        assert VPNGetVPNConfigV3UseCase.server_ip_addresses([server]) == {server.uuid: EXIT_IP}
