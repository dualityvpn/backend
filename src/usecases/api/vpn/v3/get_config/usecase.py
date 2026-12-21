import asyncio
import uuid
import random
from ipaddress import IPv4Address
from typing import Self
from uuid import UUID

from sdk.geolocation import LocationInfo
from sdk.usecase.use_case import BaseUseCaseResponse
from model.account import UserAccount
from model.vpn.server import VPNServer
from model.vpn.region import VPNRegion
from model.vpn.access import VPNAUserAccess, VPNXrayDualityClientConfig
from pydantic_extra_types.country import CountryAlpha2

from usecases.storage.lock import DMELock
from interfaces import UserTrafficInterface
from usecases.api.referral.service import ReferralService
from sdk.lock import Lock

from sdk.xtls.models import (
    OutboundObject, StreamSettingsObject, RoutingObject,
    RoutingRuleObject, BalancerObject, NetworkType,
    MuxObject, ObservatoryObject, ProxySettingsObject,
    TrojanServerObject, TrojanSettingsObject
)
from sdk.xtls.models.base import ProtocolType, TransportType, DomainStrategy
from sdk.xtls.models.security import SecurityType, TlsFingerprint, TlsSettingsObject
from sdk.xtls.models.transport import WebSocketSettingsObject
from settings import Settings

from .request import VPNGetConfigV3Request
from .response import VPNGetConfigV3Response
from ...base import Routing, RoutingMode
from ...v2.get_config.usecase import VPNGetVPNConfigV2UseCase
from ...exceptions import (
    BaseVPNAvailabilityException,
    UserLimitExceeded
)
from ...v2.routing.get import GEOSITE_COUNTRIES, GetAvailableRoutesUseCase
from ...bridging import is_bridged_country
from dataclasses import dataclass, field
from collections import defaultdict


@dataclass
class RegionConfig:
    """Configuration for a VPN region's servers and access."""
    country_code: str
    egress_access: list[VPNAUserAccess]
    bridge_access: list[VPNAUserAccess]
    direct_prefix: str
    proxy_prefix: str
    main_balancer_tag: str
    fallback_balancer_tag: str
    # IPv4 address per server id, published as `ip_address` on the outbounds the client dials
    # itself (exit servers without a bridge, bridges). Empty publishes none: the subscription
    # formats for third-party clients leave it out.
    server_ip_addresses: dict[UUID, IPv4Address] = field(default_factory=dict)


class VPNGetVPNConfigV3UseCase(VPNGetVPNConfigV2UseCase):

    BLOCK_TORRENT: bool = True
    ALWAYS_ENABLE_BRIDGING: bool = False
    BRIDGE_MIXED_MODE: bool = False  # True = bridge + direct, False = bridge only

    async def __execute__(
        self: Self,
        request: VPNGetConfigV3Request,
    ) -> BaseUseCaseResponse[VPNGetConfigV3Response]:
        user: UserAccount | None = await self.find_user_by_user_id(request.token.user_id)
        self.check_user(user)
        traffic_interface: UserTrafficInterface = UserTrafficInterface(user_id=user.uuid)
        if await traffic_interface.is_suspended():
            raise UserLimitExceeded()
        region: VPNRegion | None = await self.get_region(request.group_id)
        if not region or not region.is_available:
            raise BaseVPNAvailabilityException(status=404, message="Unknown server group requested")
        if request.routing:
            await self.check_routing_rules_v2(
                request,
                region,
                user=user,
                location=request.location
            )
        request.requested_region = region.country_code

        lock: Lock = DMELock.create_lock(
            resource=str(f"issueAccessUser:{user.uuid}"),
            timeout=30,
            blocking=True,
            blocking_timeout=10
        )

        async with lock as _lock:
            assert await _lock.owned()
            enable_bridging: bool = self.enable_bridging(user, request)
            tls_fingerprint: TlsFingerprint | None = request.tls_fingerprint
            servers: list[VPNServer] = await self.get_servers(region.servers, is_premium=user.tier.is_premium)
            if not servers:
                raise BaseVPNAvailabilityException(
                    status=404,
                    message=f"No available servers for {region.country_code}"
                )
            bridges: list[VPNServer] = list()
            if enable_bridging:
                bridges: list[VPNServer] = await self.get_bridge_servers(is_premium=user.tier.is_premium)
            egress_access, bridge_access = await asyncio.gather(
                asyncio.gather(*[self._get_or_issue_access(user, server) for server in servers]),
                asyncio.gather(*[self._get_or_issue_access(user, bridge) for bridge in bridges])
            )
            egress_access: list[VPNAUserAccess] = [access for access in egress_access if access is not None]
            bridge_access: list[VPNAUserAccess] = [access for access in bridge_access if access is not None]
            if not egress_access:
                raise BaseVPNAvailabilityException(
                    status=503,
                    message=f"Failed to obtain access for any server in {region.country_code}, "
                            f"try to use another region"
                )

            # Determine additional regions from routing rules
            additional_regions: dict[str, RegionConfig] = {}
            if request.routing and request.routing.geo:
                geo_countries: set[str] = {
                    target.upper() for target in request.routing.geo.values()
                    if target != self.DIRECT_OUT_TAG
                }
                # Remove main region if present (already fetched)
                geo_countries.discard(region.country_code.upper())
                if geo_countries:
                    additional_regions = await self._fetch_geo_region_servers(
                        user=user,
                        region_codes=list(geo_countries),
                        bridges=bridges
                    )

            # Create main region config with unique prefix to avoid selector collision
            # (selectors are prefix-based, so "straight_" would match "straight_de_")
            main_country_lower = region.country_code.lower()
            main_region = RegionConfig(
                country_code=region.country_code.upper(),
                egress_access=egress_access,
                bridge_access=bridge_access,
                direct_prefix=f"{self.DIRECT_GROUP}{main_country_lower}_",
                proxy_prefix=f"{self.PROXY_GROUP}{main_country_lower}_",
                main_balancer_tag="main_balancer",
                fallback_balancer_tag="fallback_balancer",
                server_ip_addresses=self.server_ip_addresses(servers + bridges),
            )

            # Create XRAY config with multi-region support
            xray_config, tag_geo_map = self.create_xray_config_multi_region(
                main_region=main_region,
                additional_regions=additional_regions,
                tls_fingerprint=tls_fingerprint,
            )

            await self.set_default_limit(user)
            self.logger.info(
                f"Config served: {request.location.country_code}->{region.country_code}."
                f"Bridged: {enable_bridging}, TLS fingerprint: {tls_fingerprint}, "
                f"egress servers: {len(egress_access)}, "
                f"geo_regions: {list(additional_regions.keys())}, "
                f"is_mobile: {request.location.is_mobile_isp}"
            )

            # Add routing rules for geo-based routing
            if request.routing:
                self.add_routing_rules(xray_config, request.routing, tag_geo_map)

            self.block_torrent(xray_config)
            self.add_direct_domain_rules(xray_config)
        # A config served is the account's connection: a referral code it entered gives its reward now.
        await ReferralService().reward_first_connection(user.uuid)
        return BaseUseCaseResponse(xray_config)


    async def _get_or_issue_access(
        self,
        user: UserAccount,
        server: VPNServer
    ) -> VPNAUserAccess | None:
        """
        Get existing access, claim from pool, or issue new one.
        Priority: existing > pool > on-demand
        Returns None on failure.
        """
        try:
            # 1. Check for existing access (backward compatible)
            access: VPNAUserAccess | None = await self.get_existing_access(user=user, server=server)
            if access:
                return access

            # 2. Try to claim from pool (fast path) - only if pool is enabled
            if Settings.ACCESS_POOL_ENABLED:
                from interfaces.vpn import AccessPoolInterface
                pool_interface = AccessPoolInterface(server)
                pooled_access = await pool_interface.claim_access(user.uuid)
                if pooled_access:
                    self.logger.info(
                        f"Claimed pooled access for user {user.uuid} on server {server.uuid}"
                    )
                    return pooled_access

                # Pool is empty - heartbeat will replenish it automatically
                self.logger.warning(
                    f"Pool empty for server {server.uuid}, falling back to on-demand"
                )

            # 3. Fallback: issue on-demand (slow path)
            access = await self.issue_access(user, server)
            return access

        except Exception as e:
            self.logger.exception(f"Failed to get/issue access for server {server.uuid}: {e}")
            return None

    async def _fetch_geo_region_servers(
        self,
        user: UserAccount,
        region_codes: list[str],
        bridges: list[VPNServer]
    ) -> dict[str, RegionConfig]:
        """
        Fetch servers and access for additional geo-routing regions.
        Returns a mapping of country code (uppercase) to RegionConfig.
        """
        if not region_codes:
            return {}

        results: dict[str, RegionConfig] = {}

        # Get servers for all requested countries
        servers: list[VPNServer] = await self.get_servers_by_countries(
            region_codes, is_premium=user.tier.is_premium
        )

        if not servers:
            return {}

        # Group servers by country
        servers_by_country: dict[str, list[VPNServer]] = defaultdict(list)
        for server in servers:
            servers_by_country[server.country_code.upper()].append(server)

        # Get bridge access (shared across all geo regions)
        bridge_access: list[VPNAUserAccess] = []
        if bridges:
            bridge_access_results = await asyncio.gather(
                *[self._get_or_issue_access(user, bridge) for bridge in bridges]
            )
            bridge_access = [a for a in bridge_access_results if a is not None]

        # Fetch access for each region's servers
        for country_code, country_servers in servers_by_country.items():
            egress_access_results = await asyncio.gather(
                *[self._get_or_issue_access(user, s) for s in country_servers]
            )
            egress_access = [a for a in egress_access_results if a is not None]

            if egress_access:
                country_lower = country_code.lower()
                results[country_code] = RegionConfig(
                    country_code=country_code,
                    egress_access=egress_access,
                    bridge_access=bridge_access,
                    direct_prefix=f"straight_{country_lower}_",
                    proxy_prefix=f"proxied_{country_lower}_",
                    main_balancer_tag=f"balancer_{country_lower}_main",
                    fallback_balancer_tag=f"balancer_{country_lower}_fallback",
                    server_ip_addresses=self.server_ip_addresses(country_servers + bridges),
                )

        return results

    @classmethod
    def ensure_blackhole_outbound(cls, config: VPNGetConfigV3Response) -> None:
        # Balancers use BLACKHOLE_TAG as fallbackTag, so the outbound must exist
        # unconditionally - independent of BLOCK_TORRENT.
        if any(o.tag == cls.BLACKHOLE_TAG for o in config.outbounds):
            return
        config.outbounds.append(
            OutboundObject(
                protocol=ProtocolType.BLACKHOLE,
                settings={},
                tag=cls.BLACKHOLE_TAG,
            )
        )

    @classmethod
    def block_torrent(cls, config: VPNGetConfigV3Response):
        if not cls.BLOCK_TORRENT:
            return
        block_torrent_rule = RoutingRuleObject(
            protocol=["bittorrent"],
            outboundTag=cls.BLACKHOLE_TAG
        )
        if config.routing.rules:
            config.routing.rules.insert(0, block_torrent_rule)
        else:
            config.routing.rules = [block_torrent_rule]

    @classmethod
    def add_routing_rules(
            cls,
            xray_config: VPNGetConfigV3Response,
            routing: Routing,
            tag_geo_map: dict[str, str]
    ) -> None:
        """
        Add geo-based routing rules to the XRAY config.

        Args:
            xray_config: The XRAY configuration to modify
            routing: User's routing preferences (mode + geo mappings)
            tag_geo_map: Mapping from country code (uppercase) to balancer tag
        """
        # Save default rules (main balancer rule) to restore later
        default_rules: list[RoutingRuleObject] = list()
        if xray_config.routing.rules:
            default_rules = list(xray_config.routing.rules)
            xray_config.routing.rules = []

        # Generate routing rules for each geo mapping
        for source_country, target_country in routing.geo.items():
            source_lower = source_country.lower()
            is_direct_out = target_country == cls.DIRECT_OUT_TAG

            if is_direct_out:
                # Route to direct_out outbound
                target_tag = cls.DIRECT_OUT_TAG
            else:
                # Route to region's balancer
                target_tag = tag_geo_map.get(target_country.upper())
                if not target_tag:
                    # Skip if no servers available for this region
                    continue

            # GeoIP rule (traffic destined for source country IPs)
            geoip_rule = RoutingRuleObject(
                type="field",
                ip=[f"geoip:{source_lower}"],
                network=NetworkType.TCP_UDP,
                outboundTag=target_tag if is_direct_out else None,
                balancerTag=target_tag if not is_direct_out else None
            )
            xray_config.routing.rules.append(geoip_rule)

            # GeoSite rule (domains associated with source country)
            if source_country.upper() in GEOSITE_COUNTRIES:
                geosite_rule = RoutingRuleObject(
                    type="field",
                    domain=[f"geosite:category-{source_lower}"],
                    network=NetworkType.TCP_UDP,
                    outboundTag=target_tag if is_direct_out else None,
                    balancerTag=target_tag if not is_direct_out else None
                )
                xray_config.routing.rules.append(geosite_rule)

        # Handle routing mode
        if routing.mode == RoutingMode.EXCLUSIVE:
            # EXCLUSIVE: All unmatched traffic goes direct
            catch_all_rule = RoutingRuleObject(
                type="field",
                network=NetworkType.TCP_UDP,
                outboundTag=cls.DIRECT_OUT_TAG
            )
            xray_config.routing.rules.append(catch_all_rule)
        else:
            # INCLUSIVE: Restore default rules (routes unmatched to main VPN)
            xray_config.routing.rules.extend(default_rules)

    def create_xray_config_multi_region(
            self,
            main_region: RegionConfig,
            additional_regions: dict[str, RegionConfig],
            tls_fingerprint: TlsFingerprint | None = None,
    ) -> tuple[VPNGetConfigV3Response, dict[str, str]]:
        """
        Creates XRAY config with multi-region support for geo-routing.
        Returns (config, tag_geo_map) where tag_geo_map maps country_code -> balancer_tag.

        Args:
            main_region: The region the client asked for.
            additional_regions: The regions of its geo-routing rules, by country code.
            tls_fingerprint: The uTLS fingerprint of every Trojan outbound (direct, bridge and
                through a bridge: the client makes each of their TLS handshakes); None sets none.
        """
        xray_config = VPNGetConfigV3Response(config_id=uuid.uuid4())
        all_outbounds: list[OutboundObject] = []
        all_balancers: list[BalancerObject] = []
        tag_geo_map: dict[str, str] = {}
        observatory_selectors: list[str] = []

        # Helper to create outbounds and balancers for a region
        def create_region_components(
            region: RegionConfig
        ) -> tuple[list[OutboundObject], list[BalancerObject]]:
            outbounds: list[OutboundObject] = []

            # Create bridge outbounds for this region
            proxies: list[OutboundObject] = []
            proxy_links: list[ProxySettingsObject] = []
            if region.bridge_access:
                for access in region.bridge_access:
                    bridge_tag = f"{self.BRIDGE_GROUP}{region.country_code.lower()}_{self.create_tag()}"
                    bridge_out = self.create_outbound_xray(
                        access,
                        is_bridge=True,
                        tag=bridge_tag,
                        ip_address=region.server_ip_addresses.get(access.server_id),
                        fingerprint=tls_fingerprint,
                    )
                    proxies.append(bridge_out)
                    proxy_links.append(ProxySettingsObject(tag=bridge_out.tag, transportLayer=True))

            # Create egress outbounds
            for access in region.egress_access:
                # Direct connection — skip when bridges active and mixed mode off
                if not region.bridge_access or self.BRIDGE_MIXED_MODE:
                    direct_tag = f"{region.direct_prefix}{self.create_tag()}"
                    direct = self.create_outbound_xray(
                        access,
                        tag=direct_tag,
                        ip_address=region.server_ip_addresses.get(access.server_id),
                        fingerprint=tls_fingerprint,
                    )
                    outbounds.append(direct)

                # Proxied connections (one per bridge)
                for proxy_link in proxy_links:
                    proxied_tag = f"{region.proxy_prefix}{self.create_tag()}"
                    proxied = self.create_outbound_xray(
                        access, proxy_link, tag=proxied_tag, fingerprint=tls_fingerprint
                    )
                    outbounds.append(proxied)

            # Add bridge outbounds
            outbounds.extend(proxies)

            # Create balancers for this region
            balancers: list[BalancerObject] = []
            bridge_only = bool(proxy_links) and not self.BRIDGE_MIXED_MODE

            # Fallback balancer (proxied connections, leastPing) — only in mixed mode
            fallback_balancer: BalancerObject | None = None
            if proxy_links and self.BRIDGE_MIXED_MODE:
                fallback_balancer = BalancerObject(
                    tag=region.fallback_balancer_tag,
                    selector=[region.proxy_prefix],
                    strategy={"type": self.BALANCER_STRATEGY_LEAST_PING},
                    fallbackTag=self.BLACKHOLE_TAG
                )
                balancers.append(fallback_balancer)

            if bridge_only:
                # Bridge only: main balancer uses proxied connections directly
                main_balancer = BalancerObject(
                    tag=region.main_balancer_tag,
                    selector=[region.proxy_prefix],
                    strategy={"type": self.BALANCER_STRATEGY_LEAST_PING},
                    fallbackTag=self.BLACKHOLE_TAG
                )
            else:
                # No bridges or mixed mode: main balancer uses direct connections
                main_balancer = BalancerObject(
                    tag=region.main_balancer_tag,
                    selector=[region.direct_prefix],
                    strategy={"type": self.BALANCER_STRATEGY_ROUNDROBIN},
                    fallbackTag=fallback_balancer.tag if fallback_balancer else self.BLACKHOLE_TAG
                )
            balancers.insert(0, main_balancer)

            return outbounds, balancers

        # Create components for main region
        main_outbounds, main_balancers = create_region_components(main_region)
        all_outbounds.extend(main_outbounds)
        all_balancers.extend(main_balancers)
        tag_geo_map[main_region.country_code] = main_region.main_balancer_tag
        if main_region.bridge_access and not self.BRIDGE_MIXED_MODE:
            observatory_selectors.append(main_region.proxy_prefix)
        else:
            observatory_selectors.append(main_region.direct_prefix)
            if main_region.bridge_access:
                observatory_selectors.append(main_region.proxy_prefix)

        # Create components for each additional region
        for country_code, region in additional_regions.items():
            region_outbounds, region_balancers = create_region_components(region)
            all_outbounds.extend(region_outbounds)
            all_balancers.extend(region_balancers)
            tag_geo_map[country_code] = region.main_balancer_tag
            if region.bridge_access and not self.BRIDGE_MIXED_MODE:
                observatory_selectors.append(region.proxy_prefix)
            else:
                observatory_selectors.append(region.direct_prefix)
                if region.bridge_access:
                    observatory_selectors.append(region.proxy_prefix)

        # Add direct_out outbound
        direct_outbound = OutboundObject(
            protocol=ProtocolType.FREEDOM,
            tag=self.DIRECT_OUT_TAG,
            settings={}
        )
        all_outbounds.append(direct_outbound)

        # Create observatory
        observatory = ObservatoryObject(
            subjectSelector=observatory_selectors,
            probeURL="https://www.google.com/generate_204",
            probeInterval="2m",
            enableConcurrency=True
        )

        # Create routing object with balancers
        routing = RoutingObject(
            domainMatcher="hybrid",
            domainStrategy=DomainStrategy.IP_ON_DEMAND,
            rules=[],
            balancers=all_balancers
        )

        # Default routing rule: use main region balancer
        default_balancer_rule = RoutingRuleObject(
            balancerTag=main_region.main_balancer_tag,
            network=NetworkType.TCP_UDP
        )
        routing.rules.append(default_balancer_rule)

        xray_config.routing = routing
        xray_config.outbounds = all_outbounds
        xray_config.observatory = observatory

        self.ensure_blackhole_outbound(xray_config)

        return xray_config, tag_geo_map

    def create_xray_config(
            self,
            egress_access_list: list[VPNAUserAccess],
            bridge_access_list: list[VPNAUserAccess],
    ) -> VPNGetConfigV3Response:
        xray_config = VPNGetConfigV3Response(config_id=uuid.uuid4())
        outbounds: list[OutboundObject] = []

        proxies: list[OutboundObject] = []
        proxy_links: list[ProxySettingsObject] = []
        if bridge_access_list:
            proxies: list[OutboundObject] = [
                self.create_outbound_xray(access, is_bridge=True)
                for access in bridge_access_list
            ]
            proxy_links: list[ProxySettingsObject] = [
                ProxySettingsObject(tag=proxy.tag, transportLayer=True)
                for proxy in proxies
            ]

        # Create outbounds for each access
        for access in egress_access_list:
            # Create direct version for DIRECT_GROUP
            direct: OutboundObject = self.create_outbound_xray(access)
            outbounds.append(direct)

            for proxy_link in proxy_links:
                proxied: OutboundObject = self.create_outbound_xray(access, proxy_link)
                outbounds.append(proxied)

        for proxy in proxies:
            outbounds.append(proxy)

        # Add direct outbound for fallback
        direct_outbound = OutboundObject(
            protocol=ProtocolType.FREEDOM,
            tag=self.DIRECT_OUT_TAG,
            settings={}
        )
        outbounds.append(direct_outbound)

        routing = RoutingObject(
            domainMatcher="hybrid",
            domainStrategy=DomainStrategy.IP_ON_DEMAND,
            rules=[],
            balancers=[]
        )
        xray_config.routing = routing

        # Create selector tags for load balancing (exclude direct and bridge)
        exclude_tags = {self.DIRECT_OUT_TAG}
        for proxy in proxy_links:
            exclude_tags.add(proxy.tag)

        # NB: for balancer with type "leastPing" we need to specify an observatory
        observatory = ObservatoryObject(
            subjectSelector=[self.DIRECT_GROUP],
            probeURL="https://www.google.com/generate_204",
            probeInterval="2m"
        )

        fallback_balancer: BalancerObject | None = None
        if proxy_links:
            observatory.subject_selector.append(self.PROXY_GROUP)
            fallback_balancer = BalancerObject(
                tag="fallback_balancer",
                selector=[self.PROXY_GROUP],
                strategy={
                    # roundrobin
                    "type": self.BALANCER_STRATEGY_LEAST_PING
                },
                fallbackTag=self.BLACKHOLE_TAG
            )

        # Create balancer object
        balancer = BalancerObject(
            tag="main_balancer",
            selector=[self.DIRECT_GROUP],
            strategy={
                "type": self.BALANCER_STRATEGY_ROUNDROBIN,
            },
            fallbackTag=fallback_balancer.tag if fallback_balancer else self.BLACKHOLE_TAG
        )

        # Create routing rules for load balancing
        # Note: Only use balancerTag, not outboundTag (they are mutually exclusive)
        # We need to specify a condition for the rule to be valid
        balancer_routing = RoutingRuleObject(
            balancerTag="main_balancer",
            network=NetworkType.TCP_UDP  # Match all TCP and UDP traffic
        )
        xray_config.routing.balancers.append(balancer)
        if fallback_balancer:
            xray_config.routing.balancers.append(fallback_balancer)
        xray_config.observatory = observatory
        xray_config.routing.rules.append(balancer_routing)
        xray_config.outbounds = outbounds

        self.ensure_blackhole_outbound(xray_config)

        return xray_config

    @classmethod
    def add_direct_domain_rules(cls, xray_config: VPNGetConfigV3Response) -> None:
        """Route the hosts of Settings.VPN_DIRECT_DOMAINS outside the tunnel."""
        if not Settings.VPN_DIRECT_DOMAINS:
            return

        direct_domain_rule = RoutingRuleObject(
            type="field",
            domain=[f"domain:{d}" for d in Settings.VPN_DIRECT_DOMAINS],
            network=NetworkType.TCP_UDP,
            outboundTag=cls.DIRECT_OUT_TAG
        )

        # Insert at the beginning for highest priority
        if xray_config.routing.rules:
            xray_config.routing.rules.insert(0, direct_domain_rule)
        else:
            xray_config.routing.rules = [direct_domain_rule]

    @staticmethod
    def server_ip_addresses(servers: list[VPNServer]) -> dict[UUID, IPv4Address]:
        """The IPv4 address of each server, by server id, for `RegionConfig.server_ip_addresses`."""
        return {server.uuid: server.server.address for server in servers}

    @classmethod
    def enable_bridging(cls, user: UserAccount, request: VPNGetConfigV3Request) -> bool:
        if cls.ALWAYS_ENABLE_BRIDGING:
            return True
        return is_bridged_country(request.country_code)

    def create_outbound_xray(
            self,
            access: VPNAUserAccess,
            proxy_settings: ProxySettingsObject | None = None,
            is_bridge: bool = False,
            tag: str | None = None,
            ip_address: IPv4Address | None = None,
            fingerprint: TlsFingerprint | None = None,
    ) -> OutboundObject:
        """
        One Trojan/WS/TLS outbound to the server of `access`.

        Args:
            access: The account's credentials on the server.
            proxy_settings: The bridge outbound this one is carried through, if any.
            is_bridge: Whether the server is a bridge (picks the tag prefix).
            tag: The outbound tag; generated from the group prefix when absent.
            ip_address: The server's IPv4 address, published as `ip_address` next to the host
                name so the client can dial it without DNS. Only for an outbound the client
                dials itself: an outbound carried through a bridge is reached by the bridge.
            fingerprint: The uTLS client fingerprint of the TLS handshake; None sets none.
        """
        client_config: VPNXrayDualityClientConfig = access.server.settings
        if tag is None:
            prefix: str = self.PROXY_GROUP if proxy_settings else self.DIRECT_GROUP
            if is_bridge:
                prefix = self.BRIDGE_GROUP
            tag: str = self.create_tag(prefix=prefix)
        # Create TLS settings
        tls_settings = TlsSettingsObject(
            serverName=client_config.tls_route.server_name,
            allowInsecure=client_config.tls_route.insecure,
            alpn=client_config.tls_route.alpn,
            maxVersion="1.3",
            minVersion="1.2",
            cipherSuites="TLS_AES_128_GCM_SHA256:TLS_AES_256_GCM_SHA384:TLS_CHACHA20_POLY1305_SHA256",
            enableSessionResumption=True,
            rejectUnknownSni=False,
            fingerprint=fingerprint,
        )

        # Create WebSocket settings
        ws_settings = WebSocketSettingsObject(
            path=client_config.ws_route.path,
            host=client_config.tls_route.server_name,
            headers={
                "Host": client_config.tls_route.server_name,
                "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/91.0.4472.124 Safari/537.36"
            }
        )

        # Create stream settings combining TLS and WebSocket
        stream_settings = StreamSettingsObject(
            network=TransportType.WS,
            security=SecurityType.TLS,
            wsSettings=ws_settings,
            tlsSettings=tls_settings,
        )
        # Create outbound configuration
        outbound = OutboundObject(
            protocol=ProtocolType.TROJAN,
            mux=MuxObject(enabled=True, concurrency=8, xudpConcurrency=16, xudpProxyUDP443="allow"),
            tag=tag,
            settings=TrojanSettingsObject(
                servers=[TrojanServerObject(
                    address=client_config.trojan.address,
                    port=client_config.trojan.port,
                    password=client_config.trojan.password,
                    email=str(client_config.user_id),
                    ip_address=ip_address,
                )]
            ).to_settings(),
            streamSettings=stream_settings,
            proxySettings=proxy_settings
        )
        return outbound

    async def check_routing_rules_v2(
            self,
            request: VPNGetConfigV3Request,
            region: VPNRegion,
            location: LocationInfo | None,
            user: UserAccount
    ):
        if request.routing.mode == RoutingMode.EXCLUSIVE and self.DIRECT_OUT_TAG in request.routing.flat_routes():
            raise BaseVPNAvailabilityException(
                status=404,
                message=f"Requested route error, {self.DIRECT_OUT_TAG} conflicts with mode: {request.routing.mode}"
            )
        for _from, _to in request.routing.geo.items():
            if _from == self.DIRECT_OUT_TAG:
                raise BaseVPNAvailabilityException(
                    status=404,
                    message=f"Requested route error, from route cant be: {_from}"
                )
            # Allow source gateway to be same as default region gateway
            if _from.lower() == region.country_code.lower():
                pass
                # raise BaseVPNAvailabilityException(
                #     status=404,
                #     message=f"Requested route error, default: {region.country_code}, conflicts with rule: {_from}:{_to}"  # noqa
                #     # noqa
                # )
            available_routes = await GetAvailableRoutesUseCase.generate_from_current_infra(
                location=location,
                is_premium=user.tier.is_premium
            )
            if _to != self.DIRECT_OUT_TAG and _to not in available_routes.get(_from, list()):
                raise BaseVPNAvailabilityException(
                    status=404,
                    message="Requested route not supported, advise with /availableRoutes"
                )
