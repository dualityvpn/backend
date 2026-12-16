"""GET /v1/sub/<token>: the subscription body and headers a third-party VPN client reads."""
import base64
import json
from datetime import datetime, timedelta
from typing import Self
from uuid import UUID

from interfaces import UserTrafficInterface
from model.account import UserAccount
from model.vpn.access import VPNAUserAccess
from model.vpn.server import VPNServer
from sdk.datetimes import as_utc
from sdk.usecase import ApplicationError
from sdk.usecase.use_case import BaseUseCaseResponse
from settings import Settings
from usecases.api.internal.subscribe.usecase import SubscribeDualityNodesListUseCase
from usecases.api.referral.service import ReferralService
from usecases.storage.shortcuts import cache_storage

from ..bridging import is_bridged_country
from ..v3.get_config.usecase import RegionConfig
from .credentials import RegionServers, SubscriptionCredentials
from .format import SubscriptionFormat, resolve_format
from .models import ServeSubscriptionRequest, SubscriptionContent
from .region_names import region_name
from .usage import traffic_usage

# Local proxy ports of the xray JSON configs: the usual SOCKS and HTTP ports
# of Xray-core clients, bound to loopback.
SOCKS_PORT = 10808
HTTP_PORT = 10809
# How long a subscription keeps the bridge chain after a bridged fetch: a
# refresh made through the VPN comes from the exit node.
BRIDGE_MEMORY = timedelta(days=30)


class ServeSubscriptionUseCase(SubscriptionCredentials):

    async def __execute__(
        self: Self,
        request: ServeSubscriptionRequest,
    ) -> BaseUseCaseResponse[SubscriptionContent]:
        user: UserAccount = request.user
        subscription_format: SubscriptionFormat = resolve_format(request.requested_format, request.user_agent)

        if not await self.may_connect(user):
            # A valid, empty subscription: the client refreshes cleanly and
            # shows the usage and expiry from the headers.
            return await self.content(user, subscription_format, configs=[], links=[])

        regions: list[RegionServers] = await self.regions_for(user)
        bridges: list[VPNServer] = []
        if subscription_format == SubscriptionFormat.XRAY_JSON:
            if await self.bridging(user, request):
                bridges = await self.get_bridge_servers(is_premium=user.tier.is_premium)
        access: dict[UUID, VPNAUserAccess] = await self.access_for(user, regions, bridges)
        await self.set_default_limit(user)
        # As for POST /v3/vpn/config: a referral code the account entered gives its reward at this connection.
        await ReferralService().reward_first_connection(user.uuid)

        if subscription_format == SubscriptionFormat.XRAY_JSON:
            configs = self.xray_configs(regions, bridges, access)
            return await self.content(user, subscription_format, configs=configs, links=[])
        return await self.content(user, subscription_format, configs=[], links=self.links(regions, access))

    async def may_connect(self, user: UserAccount) -> bool:
        """The conditions of ``POST /v3/vpn/config``: same account checks, same traffic suspension."""
        try:
            self.check_user(user)
        except ApplicationError:
            return False
        return not await UserTrafficInterface(user_id=user.uuid).is_suspended()

    async def bridging(self, user: UserAccount, request: ServeSubscriptionRequest) -> bool:
        """
        Whether the configs chain through the bridges: the caller is in a
        bridged country (``is_bridged_country``, as for the apps), or was within
        ``BRIDGE_MEMORY``, or asked with ``?bridge=``.
        """
        if request.bridge is not None:
            return request.bridge
        key = f"subscription:bridged:{user.uuid}"
        try:
            if request.location and is_bridged_country(request.location.country_code):
                await cache_storage().set(key, 1, ex=BRIDGE_MEMORY)
                return True
            return self.ALWAYS_ENABLE_BRIDGING or bool(await cache_storage().get(key))
        except Exception as e:  # noqa
            self.logger.warning("subscription: bridge memory unavailable (%s)", type(e).__name__)
            return self.ALWAYS_ENABLE_BRIDGING

    @staticmethod
    def links(
            regions: list[RegionServers],
            access: dict[UUID, VPNAUserAccess],
    ) -> list[str]:
        """One ``trojan://`` link per server the user has credentials on, named by region."""
        links: list[str] = []
        for entry in regions:
            held = [access[server.uuid] for server in entry.servers if server.uuid in access]
            for number, server_access in enumerate(held, start=1):
                name = region_name(entry.region.country_code) + (f" {number}" if len(held) > 1 else "")
                links.append(SubscribeDualityNodesListUseCase.create_subscription_url(server_access, name=name))
        return links

    def xray_configs(
            self,
            regions: list[RegionServers],
            bridges: list[VPNServer],
            access: dict[UUID, VPNAUserAccess],
    ) -> list[dict]:
        """One complete xray config per region, built by the builder of ``POST /v3/vpn/config``."""
        bridge_access = [access[bridge.uuid] for bridge in bridges if bridge.uuid in access]
        configs: list[dict] = []
        for entry in regions:
            region = entry.region
            egress_access = [access[server.uuid] for server in entry.servers if server.uuid in access]
            if not egress_access:
                continue
            country = region.country_code.lower()
            xray_config, _ = self.create_xray_config_multi_region(
                main_region=RegionConfig(
                    country_code=region.country_code.upper(),
                    egress_access=egress_access,
                    bridge_access=bridge_access,
                    direct_prefix=f"{self.DIRECT_GROUP}{country}_",
                    proxy_prefix=f"{self.PROXY_GROUP}{country}_",
                    main_balancer_tag="main_balancer",
                    fallback_balancer_tag="fallback_balancer",
                ),
                additional_regions={},
            )
            self.block_torrent(xray_config)
            self.add_direct_domain_rules(xray_config)
            configs.append(self.standalone(xray_config.model_dump(by_alias=True, exclude_none=True, mode="json"),
                                           remarks=region_name(region.country_code)))
        return configs

    def standalone(self, config: dict, remarks: str) -> dict:
        """
        What a third-party client needs around the builder's config: a name, and
        the parts the Duality apps add themselves (local inbounds, DNS). The
        builder's outbounds, routing and observatory are passed on untouched.
        """
        config.pop("config_id", None)
        sniffing = {"enabled": True, "destOverride": ["http", "tls"], "routeOnly": False}
        return {
            "remarks": remarks,
            "log": {"loglevel": "warning"},
            "dns": {"servers": [str(address) for address in self.default_dns]},
            "inbounds": [
                {
                    "tag": "socks", "protocol": "socks", "listen": "127.0.0.1", "port": SOCKS_PORT,
                    "sniffing": sniffing, "settings": {"auth": "noauth", "udp": True},
                },
                {
                    "tag": "http", "protocol": "http", "listen": "127.0.0.1", "port": HTTP_PORT,
                    "sniffing": sniffing, "settings": {},
                },
            ],
            **config,
        }

    async def content(
            self,
            user: UserAccount,
            subscription_format: SubscriptionFormat,
            configs: list[dict],
            links: list[str],
    ) -> BaseUseCaseResponse[SubscriptionContent]:
        if subscription_format == SubscriptionFormat.XRAY_JSON:
            body, media_type = json.dumps(configs, ensure_ascii=False), "application/json"
        else:
            body = base64.b64encode("\n".join(links).encode("utf-8")).decode("ascii")
            media_type = "text/plain; charset=utf-8"
        return BaseUseCaseResponse(SubscriptionContent(
            body=body,
            media_type=media_type,
            headers=await self.headers(user),
        ))

    async def headers(self, user: UserAccount) -> dict[str, str]:
        """
        The headers subscription clients read (Happ, v2rayNG, ... all
        take the same ones): usage and expiry, the profile name, how often to refresh.
        """
        used, total = await self.usage(user)
        title: str = Settings.PRODUCT_NAME
        headers = {
            "subscription-userinfo": f"upload=0; download={used}; total={total}; expire={self.expires(user)}",
            # Non-ASCII titles must be base64; the "base64:" form is read by every client.
            "profile-title": "base64:" + base64.b64encode(title.encode("utf-8")).decode("ascii"),
            "profile-update-interval": str(Settings.SUBSCRIPTION_UPDATE_INTERVAL_HOURS),
            "content-disposition": 'attachment; filename="duality"',
            # The body holds credentials: never cached by anything in between.
            "cache-control": "no-store",
        }
        if Settings.SUBSCRIPTION_SUPPORT_URL:
            headers["support-url"] = Settings.SUBSCRIPTION_SUPPORT_URL
        return headers

    @staticmethod
    def expires(user: UserAccount) -> int:
        """Unix time the paid plan ends; 0 (no expiry) for a free or lifetime account."""
        until: datetime | None = user.tier.active_until
        if not until or user.tier.is_life_time:
            return 0
        return int(as_utc(until).timestamp())

    async def usage(self, user: UserAccount) -> tuple[int, int]:
        """(bytes used, limit in bytes or 0 for unlimited), as GET /v1/profile/limits reports them."""
        try:
            usage = await traffic_usage(user.uuid)
            return usage.used, usage.limit or 0
        except Exception as e:  # noqa
            self.logger.warning("subscription: usage unavailable (%s): user_id=%s", type(e).__name__, user.uuid)
            return 0, 0
