"""
Tests for v3 get_config blackhole fallback.

Asserts that:
- balancers fall back to BLACKHOLE_TAG, never to DIRECT_OUT_TAG;
- the blackhole outbound is always present in the generated config
  (so the fallback isn't pointing at a non-existent tag);
- block_torrent doesn't duplicate the blackhole outbound;
- BLOCK_TORRENT=False still leaves the blackhole outbound intact.
"""

import uuid
from uuid import UUID

import pytest


from usecases.api.vpn.v3.get_config.usecase import (
    VPNGetVPNConfigV3UseCase, RegionConfig
)
from usecases.api.vpn.v3.get_config.response import VPNGetConfigV3Response
from model.vpn.access import (
    VPNAUserAccess, ServerAccess, VPNXrayDualityClientConfig,
    TLSRouteConfig, WSRouteConfig, VPNTrojanClientConfig
)
from model.vpn.protocols import VPNProtocol
from sdk.xtls.models import OutboundObject
from sdk.xtls.models.base import ProtocolType


def make_access(user_id: UUID | None = None) -> VPNAUserAccess:
    inner_uuid = uuid.uuid4()
    return VPNAUserAccess(
        user_id=user_id or uuid.uuid4(),
        server_id=uuid.uuid4(),
        is_active=True,
        server=ServerAccess(
            protocol=VPNProtocol.xray_duality,
            settings=VPNXrayDualityClientConfig(
                user_id=inner_uuid,
                direct_domain="node.example.com",
                cdn_domain="cdn.example.com",
                tls_route=TLSRouteConfig(
                    server_name="node.example.com",
                    insecure=False,
                    alpn=["http/1.1"],
                ),
                ws_route=WSRouteConfig(path="/ws"),
                trojan=VPNTrojanClientConfig(
                    address="node.example.com",
                    port=443,
                    password=str(inner_uuid),
                ),
            ),
        ),
    )


def make_region(country: str = "DE", with_bridge: bool = False) -> RegionConfig:
    return RegionConfig(
        country_code=country,
        egress_access=[make_access()],
        bridge_access=[make_access()] if with_bridge else [],
        direct_prefix=f"straight_{country.lower()}_",
        proxy_prefix=f"proxied_{country.lower()}_",
        main_balancer_tag="main_balancer",
        fallback_balancer_tag="fallback_balancer",
    )


@pytest.fixture
def use_case() -> VPNGetVPNConfigV3UseCase:
    return VPNGetVPNConfigV3UseCase()


@pytest.fixture
def seed_config() -> VPNGetConfigV3Response:
    # The response model requires at least one outbound, so start with a
    # placeholder freedom outbound. Tests then verify blackhole gets added.
    return VPNGetConfigV3Response(
        config_id=uuid.uuid4(),
        outbounds=[OutboundObject(
            protocol=ProtocolType.FREEDOM,
            tag="seed",
            settings={},
        )],
    )


@pytest.mark.unit
class TestEnsureBlackholeOutbound:

    def test_adds_blackhole_when_missing(self, seed_config):
        VPNGetVPNConfigV3UseCase.ensure_blackhole_outbound(seed_config)
        blackholes = [o for o in seed_config.outbounds if o.tag == "blackhole"]
        assert len(blackholes) == 1
        assert blackholes[0].protocol == ProtocolType.BLACKHOLE

    def test_is_idempotent(self, seed_config):
        VPNGetVPNConfigV3UseCase.ensure_blackhole_outbound(seed_config)
        VPNGetVPNConfigV3UseCase.ensure_blackhole_outbound(seed_config)
        VPNGetVPNConfigV3UseCase.ensure_blackhole_outbound(seed_config)
        blackholes = [o for o in seed_config.outbounds if o.tag == "blackhole"]
        assert len(blackholes) == 1

    def test_preserves_other_outbounds(self, seed_config):
        VPNGetVPNConfigV3UseCase.ensure_blackhole_outbound(seed_config)
        tags = [o.tag for o in seed_config.outbounds]
        assert "seed" in tags
        assert "blackhole" in tags


@pytest.mark.unit
class TestMultiRegionFallback:

    def test_balancer_fallback_is_blackhole_no_bridge(self, use_case):
        region = make_region(with_bridge=False)
        config, _ = use_case.create_xray_config_multi_region(
            main_region=region, additional_regions={}
        )
        for balancer in config.routing.balancers:
            assert balancer.fallback_tag == "blackhole", (
                f"balancer {balancer.tag} falls back to {balancer.fallback_tag}, "
                f"expected 'blackhole'"
            )

    def test_balancer_fallback_is_blackhole_with_bridge(self, use_case):
        region = make_region(with_bridge=True)
        config, _ = use_case.create_xray_config_multi_region(
            main_region=region, additional_regions={}
        )
        assert config.routing.balancers, "no balancers generated"
        for balancer in config.routing.balancers:
            assert balancer.fallback_tag == "blackhole"

    def test_blackhole_outbound_present(self, use_case):
        region = make_region(with_bridge=True)
        config, _ = use_case.create_xray_config_multi_region(
            main_region=region, additional_regions={}
        )
        blackholes = [o for o in config.outbounds if o.tag == "blackhole"]
        assert len(blackholes) == 1
        assert blackholes[0].protocol == ProtocolType.BLACKHOLE

    def test_no_direct_out_fallback_anywhere(self, use_case):
        region = make_region(with_bridge=True)
        config, _ = use_case.create_xray_config_multi_region(
            main_region=region, additional_regions={}
        )
        # Sanity: ensure no balancer accidentally points at direct_out
        for balancer in config.routing.balancers:
            assert balancer.fallback_tag != "direct_out"


@pytest.mark.unit
class TestBlockTorrent:

    def test_block_torrent_does_not_duplicate_outbound(self, use_case):
        region = make_region()
        config, _ = use_case.create_xray_config_multi_region(
            main_region=region, additional_regions={}
        )
        # Now blackhole outbound is already there (added by ensure_blackhole_outbound).
        # block_torrent should add ONLY the routing rule, not a duplicate outbound.
        before = sum(1 for o in config.outbounds if o.tag == "blackhole")
        use_case.block_torrent(config)
        after = sum(1 for o in config.outbounds if o.tag == "blackhole")
        assert before == 1
        assert after == 1, "block_torrent duplicated the blackhole outbound"

    def test_block_torrent_disabled_does_not_remove_outbound(self, use_case, monkeypatch):
        monkeypatch.setattr(VPNGetVPNConfigV3UseCase, "BLOCK_TORRENT", False)
        region = make_region()
        config, _ = use_case.create_xray_config_multi_region(
            main_region=region, additional_regions={}
        )
        use_case.block_torrent(config)
        # Even with BLOCK_TORRENT off, ensure_blackhole_outbound keeps blackhole alive
        # because balancers still fall back to it.
        blackholes = [o for o in config.outbounds if o.tag == "blackhole"]
        assert len(blackholes) == 1
