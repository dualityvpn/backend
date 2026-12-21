"""Deterministic v3 configurations for snapshot tests: fixed ids, passwords and tags.

``render`` builds each scenario with the builder of ``POST /v3/vpn/config``; ``python -m
tests.vpn.config_scenarios`` prints them, which is how ``fixtures/config_v3.json`` was written.
"""
import itertools
import json
from ipaddress import IPv4Address
from uuid import UUID

from model.vpn.access import (
    ServerAccess,
    TLSRouteConfig,
    VPNAUserAccess,
    VPNTrojanClientConfig,
    VPNXrayDualityClientConfig,
    WSRouteConfig,
)
from model.vpn.protocols import VPNProtocol
from usecases.api.vpn.v3.get_config.response import VPNGetConfigV3Response
from usecases.api.vpn.v3.get_config.usecase import RegionConfig, VPNGetVPNConfigV3UseCase

CONFIG_ID = UUID("00000000-0000-4000-8000-0000000000c0")


def fixed_uuid(number: int) -> UUID:
    return UUID(f"00000000-0000-4000-8000-{number:012d}")


def make_access(number: int, host: str) -> VPNAUserAccess:
    return VPNAUserAccess(
        user_id=fixed_uuid(1),
        server_id=fixed_uuid(100 + number),
        is_active=True,
        server=ServerAccess(
            protocol=VPNProtocol.xray_duality,
            settings=VPNXrayDualityClientConfig(
                user_id=fixed_uuid(200 + number),
                direct_domain=host,
                cdn_domain=f"cdn.{host}",
                tls_route=TLSRouteConfig(server_name=host, insecure=False, alpn=["http/1.1"]),
                ws_route=WSRouteConfig(path="/ws"),
                trojan=VPNTrojanClientConfig(address=host, port=443, password=f"password-{number}"),
            ),
        ),
    )


def make_region(country: str, egress: list[VPNAUserAccess], bridges: list[VPNAUserAccess], main: bool) -> RegionConfig:
    lower = country.lower()
    return RegionConfig(
        country_code=country,
        egress_access=egress,
        bridge_access=bridges,
        direct_prefix=f"straight_{lower}_",
        proxy_prefix=f"proxied_{lower}_",
        main_balancer_tag="main_balancer" if main else f"balancer_{lower}_main",
        fallback_balancer_tag="fallback_balancer" if main else f"balancer_{lower}_fallback",
        server_ip_addresses={
            access.server_id: IPv4Address(f"203.0.113.{index}")
            for index, access in enumerate(egress + bridges, start=1)
        },
    )


def scenarios() -> dict[str, tuple[RegionConfig, dict[str, RegionConfig]]]:
    """Main region and additional regions: without a bridge (with a geo-routing region), and bridged."""
    exit_a = make_access(1, "node-a.example.com")
    exit_b = make_access(2, "node-b.example.com")
    exit_c = make_access(3, "node-c.example.com")
    bridge = make_access(4, "bridge.example.com")
    return {
        "direct": (
            make_region("DE", [exit_a, exit_b], [], main=True),
            {"NL": make_region("NL", [exit_c], [], main=False)},
        ),
        "bridged": (
            make_region("DE", [exit_a, exit_b], [bridge], main=True),
            {"NL": make_region("NL", [exit_c], [bridge], main=False)},
        ),
    }


def deterministic_use_case() -> VPNGetVPNConfigV3UseCase:
    """The use case with tags numbered in the order they are made instead of random."""
    use_case = VPNGetVPNConfigV3UseCase()
    counter = itertools.count(1)
    use_case.create_tag = lambda prefix="": f"{prefix}{next(counter):04d}"
    return use_case


def served(config: VPNGetConfigV3Response) -> dict:
    """The configuration as the endpoint serializes it, with a fixed id."""
    config.config_id = CONFIG_ID
    return json.loads(config.model_dump_json(by_alias=True))


def render(**options) -> dict[str, dict]:
    """
    Args:
        options: Passed to ``create_xray_config_multi_region``, e.g. ``tls_fingerprint``
    """
    rendered: dict[str, dict] = {}
    for name, (main_region, additional_regions) in scenarios().items():
        use_case = deterministic_use_case()
        config, _ = use_case.create_xray_config_multi_region(
            main_region=main_region, additional_regions=additional_regions, **options,
        )
        use_case.block_torrent(config)
        rendered[name] = served(config)
    return rendered


if __name__ == "__main__":
    print(json.dumps(render(), indent=2))
