import itertools
import random
import uuid
from typing import Self
from uuid import UUID

from pydantic.networks import IPv4Address
from sdk.usecase.use_case import BaseUseCaseResponse
from model.account import UserAccount
from model.vpn.server import VPNServer
from model.vpn.region import VPNRegion
from model.vpn.access import VPNAUserAccess, VPNXrayDualityClientConfig
from model.vpn.protocols import VPNProtocol
from sdk.random.name import random_name
from sdk.usecase import ApplicationError

from adapters.vpn_server.shadow_socks import VPNOutlineShadowSocksAdapter
from adapters.vpn_server.xrayduality import VPNXRAYDualityAdapter

from .request import VPNGetConfigV2Request, RouteRule
from .response import (
    BaseOutboundConfig,
    VPNSingleOutboundConfig,
    VPNGetConfigV2Response,
    DNSServers,
    ExternalRule, GeoIPRule,
    DomainRule,
    _TRULE
)
from usecases.storage.shortcuts import get_server_storage, get_vpn_access_storage, get_region_storage
from usecases.storage.lock import DMELock
from interfaces import UserTrafficInterface
from sdk.lock import Lock
from sdk.repository.mongo.query_builder import AndQueryUnit, QueryBuilder
from settings import Settings

from ...base import BaseVPNUseCase, Routing, RuleType, RoutingMode, RouteDirection
from ...exceptions import (
    BaseVPNAvailabilityException,
    UserLimitExceeded
)
from ..routing.get import GetAvailableRoutesUseCase


class VPNGetVPNConfigV2UseCase(BaseVPNUseCase):

    IS_TOGGLED_OFF = False

    @property
    def default_dns(self) -> list[IPv4Address]:
        return [
            IPv4Address("8.8.8.8"),  # Google (US)
            # IPv4Address("1.1.1.1"),  # Cloudflare (US)
            # IPv4Address("9.9.9.9"),  # Quad9 (EU)
            # IPv4Address("77.88.8.8"),  # yandex (RU)
            # IPv4Address("8.8.4.4"),
            # IPv4Address("1.0.0.1"),
            # IPv4Address("9.9.9.10"),
            # IPv4Address("77.88.8.1"),
        ]

    def __init__(self):
        # we need at least 1 region pointing to 1 server
        self.region_to_tag_map: dict[str, str] = dict(direct_out=self.DIRECT_OUT_TAG)
        self._server_tags: list[str] = list()   # maintain order

    async def __execute__(
        self: Self,
        request: VPNGetConfigV2Request,
    ) -> BaseUseCaseResponse[VPNGetConfigV2Response]:
        if self.IS_TOGGLED_OFF:
            raise ApplicationError(message="Please update your app.")
        user: UserAccount | None = await self.find_user_by_user_id(request.token.user_id)
        self.check_user(user)

        traffic_interface: UserTrafficInterface = UserTrafficInterface(user_id=user.uuid)
        if await traffic_interface.is_suspended():
            raise UserLimitExceeded()

        region: VPNRegion | None = await self.get_region(request.group_id)
        if not region:
            raise BaseVPNAvailabilityException(status=404, message="Unknown server group requested")
        if request.routing:
            await self.check_routing_rules(request, user)
        request.requested_region = region.country_code

        lock: Lock = DMELock.create_lock(
            resource=str(f"issueAccessUser:{user.uuid}"),
            timeout=30,
            blocking=True,
            blocking_timeout=10
        )

        async with lock as _lock:
            assert await _lock.owned()
            self.logger.info(f"Getting config: region={region.country_code}")
            servers: list[VPNServer] = await self.get_servers(region.servers, is_premium=user.tier.is_premium)
            if not servers:
                raise BaseVPNAvailabilityException(
                    status=404,
                    message=f"No available servers for {region.country_code}"
                )

            leaf_config: VPNGetConfigV2Response = await self.create_leaf_config(
                request=request,
                user=user,
                servers=servers
            )
            await self.set_default_limit(user)
            return BaseUseCaseResponse(leaf_config)

    async def create_leaf_config(
            self,
            request: VPNGetConfigV2Request,
            user: UserAccount,
            servers: list[VPNServer],
    ) -> VPNGetConfigV2Response:
        outbounds: dict[str, list[BaseOutboundConfig]] = dict()
        if not request.is_exclusive():
            outbounds = await self.create_outbounds(user=user, servers=servers)

        leaf_config: VPNGetConfigV2Response = VPNGetConfigV2Response(
            outbounds=list(itertools.chain.from_iterable(outbounds.values())),
            config_id=uuid.uuid4()
        )

        leaf_config.dns = DNSServers(servers=request.dns or self.default_dns)
        leaf_config.router.domain_resolve = request.resolve_dns

        direct_out = BaseOutboundConfig(tag=self.DIRECT_OUT_TAG, protocol=VPNProtocol.direct)
        if request.is_exclusive():
            leaf_config.add_gateway(direct_out, main=True)
            self.set_main_tag(tag=self.DIRECT_OUT_TAG)
        else:
            leaf_config.add_gateway(direct_out)

        if len(outbounds) > 1:
            # If there is more than one network tag -> compile it to fallback configuration
            failover_tag: str = "failover_out"
            actors: list[str] = [tag for tag in outbounds.keys()]
            random.shuffle(actors)
            failover = VPNSingleOutboundConfig(
                protocol=VPNProtocol.failover,
                settings={
                    "actors": actors,
                    "failTimeout": 3,
                    "healthCheck": True,
                    "checkInterval": 10,
                    "failover": True,
                    "fallbackCache": False,
                },
                tag="failover_out"
            )
            if request.is_exclusive():
                # self.DIRECT_OUT_TAG is main for RoutingMode.EXCLUSIVE
                leaf_config.add_gateway(failover)
            else:
                leaf_config.add_gateway(failover, main=True)
                self.set_main_tag(failover_tag)

        # Push "Custom GEO Routes" Feature
        if request.routing:
            await self.push_geo_rules(leaf_config, request.routing, request.requested_region, user)
        # Push "Exclude VPN Traffic Routing Within My Country" Feature
        self.push_rules_deprecated(leaf_config, request.rules, self.main_tag())

        if Settings.VPN_DIRECT_DOMAIN_SUFFIXES:
            leaf_config.router.rules.append(
                DomainRule(
                    domainSuffix=Settings.VPN_DIRECT_DOMAIN_SUFFIXES,
                    target=self.DIRECT_OUT_TAG,
                )
            )
        return leaf_config

    async def check_routing_rules(self, request: VPNGetConfigV2Request, user: UserAccount):
        if request.routing.mode == RoutingMode.EXCLUSIVE and self.DIRECT_OUT_TAG in request.routing.flat_routes():
            raise BaseVPNAvailabilityException(
                status=404,
                message=f"Requested route error, {self.DIRECT_OUT_TAG} conflicts with mode: {request.routing.mode}"
            )
        # The same pairs `availableRoutes` lists to this caller, as config v3 checks them
        available_routes = await GetAvailableRoutesUseCase.generate_from_current_infra(
            location=request.location,
            is_premium=user.tier.is_premium,
        )
        for _from, _to in request.routing.geo.items():
            if _from == self.DIRECT_OUT_TAG:
                raise BaseVPNAvailabilityException(
                    status=404,
                    message=f"Requested route error, from route cant be: {_from}"
                )
            if _to not in available_routes.get(_from, []):
                raise BaseVPNAvailabilityException(
                    status=404,
                    message="Requested route not supported, advise with /availableRoutes"
                )

    def main_tag(self) -> str:
        # All traffic will be directed through this tag
        return self._server_tags[0]

    def set_main_tag(self, tag: str):
        if tag in self._server_tags:
            self._server_tags.remove(tag)
        self._server_tags.insert(0, tag)

    def existing_tags(self) -> list[str]:
        return self._server_tags

    def create_tag(self, prefix: str = "") -> str:
        if prefix:
            prefix += "_"
        for _ in range(10):
            tag: str = prefix + self.route_prefix()
            if tag not in self._server_tags:
                self._server_tags.append(tag)
                return tag
        # Fallback: UUID suffix guarantees uniqueness
        tag = f"{prefix}{self.route_prefix()}_{uuid.uuid4().hex[:8]}"
        self._server_tags.append(tag)
        return tag

    async def push_geo_rules(
        self,
        leaf_config: VPNGetConfigV2Response,
        routes: Routing,
        requested_region: str,
        user: UserAccount,
    ):
        if not requested_region:
            raise ApplicationError(message="Unable to push geo rules without knowing initial requested region")
        missing_routes: set[str] = set()
        for _from, _to in routes.geo.items():
            missing_routes.add(_from)
            missing_routes.add(_to)
        # requested regions servers are already pushed to outbounds and direct tag is not a region
        missing_routes = missing_routes - {self.DIRECT_OUT_TAG, requested_region}
        if not missing_routes:
            return

        # TODO get no more than 1 server for single target region
        route_servers: list[VPNServer] = await self.get_servers_by_countries(
            list(missing_routes), is_premium=user.tier.is_premium
        )
        random.shuffle(route_servers)

        # New outbounds for custom routing
        outbounds: dict[str, list[BaseOutboundConfig]] = await self.create_outbounds(user=user, servers=route_servers)
        rules: list[_TRULE] = list()
        for _from, _to in routes.geo.items():
            target_tag: str = self.region_to_tag_map[_to]
            self.push_rules(rules, target_tag, _from)

        for gateway in list(itertools.chain.from_iterable(outbounds.values())):
            leaf_config.add_gateway(gateway)

        leaf_config.router.rules.extend(rules)

    @classmethod
    def push_rules_deprecated(
        cls,
        leaf_config: VPNGetConfigV2Response,
        rules: list[RouteRule],
        default_gateway: str,
    ):
        for rule in rules:
            if rule.type != RuleType.COUNTRY:
                continue
            tag = cls.DIRECT_OUT_TAG if rule.direction == RouteDirection.DIRECT_OUT else default_gateway
            cls.push_rules(leaf_config.router.rules, tag, rule.data)

    @staticmethod
    def push_rules(rules: list[_TRULE], tag: str, country: str):
        rules.append(ExternalRule(target=tag, external=[f"mmdb:{country.lower()}"]))
        rules.append(ExternalRule(target=tag, external=[f"site:geosite.dat:{country.lower()}"]))
        rules.append(GeoIPRule(target=tag, geoip=[country.lower()]))

    async def create_outbounds(
            self,
            user: UserAccount,
            servers: list[VPNServer],
    ) -> dict[str, list[BaseOutboundConfig]]:
        outbounds: dict[str, list[BaseOutboundConfig]] = dict()
        for server in servers:
            tag: str = self.create_tag()
            access: VPNAUserAccess | None = await self.get_existing_access(user=user, server=server)
            if not access or isinstance(access.server, VPNXrayDualityClientConfig):
                # TODO gracefully skip servers if access cannot be issued
                access: VPNAUserAccess = await self.issue_access(user, server)
            outbounds[tag] = self.access_response(access, tag)
            self.region_to_tag_map[server.country_code] = tag
        return outbounds

    @classmethod
    def route_prefix(cls) -> str:
        name: str = random_name()
        name = name.replace(" ", "_")
        return f"{name}"

    @classmethod
    async def get_region(cls, region_id: UUID) -> VPNRegion | None:
        q = AndQueryUnit()
        q.add(QueryBuilder({"id": str(region_id)}))
        return await get_region_storage().get_single(spec=q)

    @classmethod
    async def get_servers_by_countries(cls, codes: list[str], is_premium: bool = False) -> list[VPNServer]:
        q = AndQueryUnit()
        q.add(QueryBuilder({"country_code": {"$in": codes}, "is_available": True, "is_deployed": True}))

        if not is_premium:
            q.add(QueryBuilder({"is_premium": False}))
        servers: list[VPNServer] = await get_server_storage().list(spec=q)
        if is_premium:
            # Prioritize premium servers as main in chain
            servers: list[VPNServer] = sorted(servers, key=lambda s: not s.is_premium)
        return servers

    @classmethod
    async def get_servers(cls, server_ids: list[UUID], is_premium: bool = False) -> list[VPNServer]:
        q = AndQueryUnit()
        q.add(QueryBuilder({"uuid": {"$in": [str(s) for s in server_ids]}}))
        q.add(QueryBuilder({"is_available": True, "is_deployed": True}))

        if not is_premium:
            q.add(QueryBuilder({"is_premium": False}))

        q.add(QueryBuilder({"is_bridge": {"$ne": True}}))

        servers: list[VPNServer] = await get_server_storage().list(spec=q)
        if is_premium:
            # Prioritize premium servers as main in chain
            servers: list[VPNServer] = sorted(servers, key=lambda s: not s.is_premium)
        return servers

    @classmethod
    async def get_bridge_servers(cls, is_premium: bool = False) -> list[VPNServer]:
        q = AndQueryUnit()
        q.add(QueryBuilder({"is_bridge": True, "is_available": True, "is_deployed": True, "is_premium": is_premium}))
        servers: list[VPNServer] = await get_server_storage().list(spec=q)
        return servers

    @classmethod
    async def get_existing_access(cls, user: UserAccount, server: VPNServer) -> VPNAUserAccess | None:
        q = AndQueryUnit()
        q.add(QueryBuilder({"user_id": str(user.uuid), "server_id": str(server.uuid), "is_active": True}))
        return await get_vpn_access_storage().get_single(spec=q)

    @classmethod
    async def issue_access(cls, user: UserAccount, server: VPNServer) -> VPNAUserAccess:
        _map = {
            VPNProtocol.outline: VPNOutlineShadowSocksAdapter,
            VPNProtocol.xray_duality: VPNXRAYDualityAdapter
        }
        adapter = _map.get(server.protocol)

        lock: Lock = DMELock.create_lock(
            resource=str(f"issueAccessServer:{server.uuid}"),
            timeout=30,
            blocking=True,
            blocking_timeout=10
        )

        async with lock as _lock:
            # Lock every request per server
            # Some backends require to flush files on disk
            assert await _lock.owned()
            # Looked up again under the lock: two requests of one user (two devices,
            # an app connect and a subscription refresh) both find no access before
            # they get here, and the second must not create another credential.
            existing: VPNAUserAccess | None = await cls.get_existing_access(user=user, server=server)
            if existing:
                return existing
            access: VPNAUserAccess = await adapter(server=server).issue_access(for_=user)
            await get_vpn_access_storage().create(access)
            return access

    @classmethod
    def access_response(cls, access: VPNAUserAccess, tag: str) -> list[BaseOutboundConfig]:
        proto: VPNProtocol = access.server.protocol
        if proto == VPNProtocol.outline:
            raise NotImplementedError()
        elif proto == VPNProtocol.xray_duality:
            return cls.access_response_xray_duality(access, tag)
        raise RuntimeError(f"Unknown proto: {proto}")

    @classmethod
    def access_response_xray_duality(cls, access: VPNAUserAccess, tag: str) -> list[BaseOutboundConfig]:
        chain = VPNSingleOutboundConfig(
            protocol=VPNProtocol.chain,
            settings=dict(
                actors=[
                    f"{tag}_trojan_tls",
                    f"{tag}_trojan_ws",
                    f"{tag}_plain_trojan"
                ]
            ),
            tag=tag
        )

        cdn_route: bool = False
        domain: str = access.server.settings.cdn_domain if cdn_route else access.server.settings.direct_domain

        tls = VPNSingleOutboundConfig(
            protocol=VPNProtocol.tls,
            settings=dict(
                server_name=domain,
                insecure=access.server.settings.tls_route.insecure,
                alpn=access.server.settings.tls_route.alpn
            ),
            tag=f"{tag}_trojan_tls"
        )
        ws = VPNSingleOutboundConfig(
            protocol=VPNProtocol.ws,
            settings=dict(
                path=access.server.settings.ws_route.path
            ),
            tag=f"{tag}_trojan_ws"
        )
        trojan = VPNSingleOutboundConfig(
            protocol=VPNProtocol.trojan,
            settings=dict(
                address=domain,
                port=access.server.settings.trojan.port,
                password=access.server.settings.trojan.password
            ),
            tag=f"{tag}_plain_trojan"
        )

        return [chain, tls, ws, trojan]
