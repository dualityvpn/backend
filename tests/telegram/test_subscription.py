"""
The per-user subscription URL: GET /v1/sub/<token>.

The use case runs with the real config builder and the real share-link function;
storages, the node (credential issuing) and Redis are in-memory stand-ins.
"""
import asyncio
import base64
import json
from contextlib import ExitStack, contextmanager
from unittest.mock import AsyncMock, MagicMock, patch
from urllib.parse import parse_qs, unquote, urlsplit

import pytest
from uuid import uuid4


from model.vpn.region import VPNRegion
from sdk.geolocation import LocationInfo
from sdk.lock import LockAcquiringError
from usecases.api.vpn.subscription import credentials, serve
from usecases.api.vpn.subscription.format import SubscriptionFormat, format_for_user_agent, resolve_format
from usecases.api.vpn.subscription.models import ServeSubscriptionRequest
from usecases.api.vpn.subscription import issue_slots
from usecases.api.vpn.subscription.region_names import flag, region_name
from usecases.api.vpn.subscription.serve import ServeSubscriptionUseCase
from usecases.api.vpn.subscription.token import SubscriptionToken
from tests.redis_server import needs_redis, redis_url  # noqa: F401
from tests.telegram.telegram_fakes import DAY, make_access, make_server, now, telegram_user, with_subscription
from tests.fakes.locks import FakeLock
from tests.fakes.redis import FakeRedis


TOKEN = "t" * 43
HAPP = "Happ/1.70.0"
# The service's own hosts, which a client reaches outside the tunnel (Settings.VPN_DIRECT_DOMAINS).
DIRECT_DOMAINS = ["api.example.com", "api.example.net"]
# A country the tests configure as bridged (VPN_BRIDGE_COUNTRIES).
BRIDGED = "AQ"


def location(country: str) -> LocationInfo:
    return LocationInfo(country_code=country, isp="isp", is_mobile_isp=False, ip_address="198.51.100.7")


class Fleet:
    """Regions, servers and the user's stored credentials; issuing a credential is recorded."""

    def __init__(self, user):
        self.user = user
        self.regions: list[VPNRegion] = []
        self.servers = {}
        self.bridges = []
        self.stored = {}
        self.issued = []
        self.issue_delay = {}
        self.unissuable = set()

    def region(self, country: str, free: int = 0, premium: int = 0, held: bool = True) -> VPNRegion:
        from uuid import uuid4
        servers = [make_server(False) for _ in range(free)] + [make_server(True) for _ in range(premium)]
        for server in servers:
            server.country_code = country
            self.servers[server.uuid] = server
            if held:
                self.stored[server.uuid] = make_access(self.user.uuid, server)
        region = VPNRegion(
            id=uuid4(), country_code=country, is_premium=free == 0, is_available=True,
            servers=[s.uuid for s in servers],
        )
        self.regions.append(region)
        return region

    def bridge(self, is_premium: bool, held: bool = True):
        server = make_server(is_premium, is_bridge=True)
        self.bridges.append(server)
        if held:
            self.stored[server.uuid] = make_access(self.user.uuid, server)
        return server

    # stand-ins for the existing functions the use case reuses
    async def get_servers(self, server_ids, is_premium=False):
        servers = [self.servers[i] for i in server_ids if i in self.servers]
        if not is_premium:
            servers = [s for s in servers if not s.is_premium]
        return sorted(servers, key=lambda s: not s.is_premium)

    async def get_bridge_servers(self, is_premium=False):
        return [b for b in self.bridges if b.is_premium == is_premium]

    async def issue(self, user, server):
        if server.uuid in self.stored:
            return self.stored[server.uuid]
        await asyncio.sleep(self.issue_delay.get(server.uuid, 0))
        if server.uuid in self.unissuable:
            return None
        self.issued.append(server.uuid)
        self.stored[server.uuid] = make_access(user.uuid, server)
        return self.stored[server.uuid]

    async def list_access(self, spec=None, **_):
        wanted = set(spec.build_query()["$and"][1]["server_id"]["$in"])
        return [a for server_id, a in self.stored.items() if str(server_id) in wanted]


class Served:
    def __init__(self, response):
        self.response = response
        self.value = response.value

    @property
    def links(self) -> list[str]:
        text = base64.b64decode(self.value.body).decode("utf-8")
        return text.split("\n") if text else []

    @property
    def configs(self) -> list[dict]:
        return json.loads(self.value.body)

    @property
    def hosts(self) -> set[str]:
        return {urlsplit(link).hostname for link in self.links}

    def userinfo(self) -> dict[str, int]:
        return {k: int(v) for k, v in (
            part.split("=") for part in self.value.headers["subscription-userinfo"].split("; ")
        )}


@contextmanager
def subscription_environment(fleet: Fleet, traffic_suspended: bool = False, used: int = 0, limit: int | None = None,
                             lock=None, budget: int = 6, timeout: float = 8, concurrent: int = 4):
    user = fleet.user
    cache = FakeRedis()
    redis: dict = cache.data
    region_storage = MagicMock(list=AsyncMock(return_value=fleet.regions))
    access_storage = MagicMock(list=AsyncMock(side_effect=fleet.list_access))
    traffic = MagicMock()
    traffic.return_value.is_suspended = AsyncMock(return_value=traffic_suspended)
    from usecases.api.vpn.subscription.usage import TrafficUsage
    usage = TrafficUsage(used=min(used, limit) if limit is not None else used, limit=limit, next_reset=None)
    lock_factory = MagicMock()
    lock_factory.create_lock = MagicMock(return_value=lock or FakeLock())
    with ExitStack() as stack:
        stack.enter_context(patch.object(SubscriptionToken, "find_user", new=AsyncMock(
            side_effect=lambda token: user if token == TOKEN else None
        )))
        stack.enter_context(patch.object(credentials, "get_region_storage", return_value=region_storage))
        stack.enter_context(patch.object(credentials, "get_vpn_access_storage", return_value=access_storage))
        stack.enter_context(patch.object(serve, "cache_storage", return_value=cache))
        stack.enter_context(patch.object(issue_slots, "cache_storage", return_value=cache))
        stack.enter_context(patch.object(credentials, "DMELock", lock_factory))
        stack.enter_context(patch.object(serve, "UserTrafficInterface", traffic))
        stack.enter_context(patch.object(serve, "traffic_usage", new=AsyncMock(return_value=usage)))
        stack.enter_context(patch.object(serve.Settings, "VPN_DIRECT_DOMAINS", DIRECT_DOMAINS))
        stack.enter_context(patch.object(serve.Settings, "VPN_BRIDGE_COUNTRIES", [BRIDGED]))
        stack.enter_context(patch.object(serve.Settings, "SUBSCRIPTION_MAX_ISSUE_PER_REQUEST", budget))
        stack.enter_context(patch.object(serve.Settings, "SUBSCRIPTION_ISSUE_TIMEOUT", timeout))
        stack.enter_context(patch.object(serve.Settings, "SUBSCRIPTION_MAX_CONCURRENT_ISSUES", concurrent))
        stack.enter_context(patch.object(ServeSubscriptionUseCase, "get_servers", new=fleet.get_servers))
        stack.enter_context(patch.object(ServeSubscriptionUseCase, "get_bridge_servers", new=fleet.get_bridge_servers))
        stack.enter_context(patch.object(
            ServeSubscriptionUseCase, "issue_access", new=staticmethod(lambda user, server: fleet.issue(user, server))
        ))
        pool = stack.enter_context(patch.object(
            ServeSubscriptionUseCase, "_get_or_issue_access", new=AsyncMock(side_effect=AssertionError("pool path"))
        ))
        default_limit = stack.enter_context(
            patch.object(ServeSubscriptionUseCase, "set_default_limit", new=AsyncMock())
        )
        connection_reward = stack.enter_context(
            patch.object(serve.ReferralService, "reward_first_connection", new=AsyncMock())
        )
        yield MagicMock(redis=redis, default_limit=default_limit, lock_factory=lock_factory,
                        connection_reward=connection_reward)


async def fetch(user_agent: str = "Shadowrocket/2070", country: str = "DE", **params) -> Served:
    user = await SubscriptionToken.find_user(TOKEN)
    response = await ServeSubscriptionUseCase().execute(ServeSubscriptionRequest(
        user=user, user_agent=user_agent, location=location(country), **params,
    ))
    return Served(response)


def accepted_user(**tier):
    return telegram_user(**tier)


class TestFormat:

    @pytest.mark.parametrize("user_agent,expected", [
        ("Happ/1.63.1", SubscriptionFormat.XRAY_JSON),
        ("Happ/2.1.0/ios", SubscriptionFormat.XRAY_JSON),
        ("Happ/1.63.0", SubscriptionFormat.LINKS),
        ("v2rayNG/1.8.29", SubscriptionFormat.XRAY_JSON),
        ("v2rayNG/1.8.5", SubscriptionFormat.LINKS),
        ("v2rayN/6.40", SubscriptionFormat.XRAY_JSON),
        ("v2rayN/6.39", SubscriptionFormat.LINKS),
        ("Streisand", SubscriptionFormat.XRAY_JSON),
        ("Shadowrocket/2070 CFNetwork/1410", SubscriptionFormat.LINKS),
        ("Karing/1.0.30", SubscriptionFormat.LINKS),
        ("v2raytun/ios", SubscriptionFormat.LINKS),
        ("Mozilla/5.0", SubscriptionFormat.LINKS),
        ("", SubscriptionFormat.LINKS),
        (None, SubscriptionFormat.LINKS),
    ])
    def test_xray_json_only_for_known_xray_core_clients_that_are_new_enough(self, user_agent, expected):
        assert format_for_user_agent(user_agent) == expected

    @pytest.mark.parametrize("requested,user_agent,expected", [
        ("json", "Shadowrocket/1", SubscriptionFormat.XRAY_JSON),
        ("xray-json", None, SubscriptionFormat.XRAY_JSON),
        ("JSON", None, SubscriptionFormat.XRAY_JSON),
        ("links", HAPP, SubscriptionFormat.LINKS),
        ("base64", HAPP, SubscriptionFormat.LINKS),
        ("nonsense", HAPP, SubscriptionFormat.XRAY_JSON),
        (None, HAPP, SubscriptionFormat.XRAY_JSON),
    ])
    def test_the_query_parameter_wins_over_the_user_agent(self, requested, user_agent, expected):
        assert resolve_format(requested, user_agent) == expected


class TestLinks:

    @pytest.mark.asyncio
    async def test_a_free_account_gets_links_to_the_free_servers_only(self):
        fleet = Fleet(accepted_user())
        fleet.region("DE", free=2, premium=1)
        fleet.region("US", premium=2)
        with subscription_environment(fleet):
            served = await fetch()

        free_hosts = {s.server.domain_name for s in fleet.servers.values() if not s.is_premium}
        assert served.hosts == free_hosts
        assert len(served.links) == 2
        assert served.value.media_type.startswith("text/plain")

    @pytest.mark.asyncio
    async def test_a_premium_account_gets_every_server(self):
        fleet = Fleet(with_subscription(accepted_user(), now() + DAY))
        fleet.region("DE", free=2, premium=1)
        fleet.region("US", premium=2)
        with subscription_environment(fleet):
            served = await fetch()
        assert served.hosts == {s.server.domain_name for s in fleet.servers.values()}

    @pytest.mark.asyncio
    async def test_a_link_is_trojan_over_websocket_and_tls_with_the_users_own_password(self):
        fleet = Fleet(accepted_user())
        region = fleet.region("DE", free=1)
        access = fleet.stored[region.servers[0]]
        with subscription_environment(fleet):
            (link,) = (await fetch()).links

        url = urlsplit(link)
        query = parse_qs(url.query)
        assert url.scheme == "trojan"
        assert url.username == access.server.settings.trojan.password
        assert (url.hostname, url.port) == (access.server.settings.trojan.address, 443)
        assert query["security"] == ["tls"]
        assert query["type"] == ["ws"]
        assert query["sni"] == query["host"] == [access.server.settings.tls_route.server_name]
        assert query["path"] == ["ws"]
        assert unquote(url.fragment) == "🇩🇪 DE"

    @pytest.mark.asyncio
    async def test_servers_of_one_region_are_numbered(self):
        fleet = Fleet(accepted_user())
        fleet.region("NL", free=2)
        with subscription_environment(fleet):
            names = [unquote(urlsplit(link).fragment) for link in (await fetch()).links]
        assert names == ["🇳🇱 NL 1", "🇳🇱 NL 2"]

    @pytest.mark.asyncio
    async def test_links_never_use_bridges(self):
        fleet = Fleet(accepted_user())
        fleet.region("DE", free=1)
        bridge = fleet.bridge(is_premium=False)
        with subscription_environment(fleet):
            served = await fetch(country=BRIDGED)
        assert bridge.server.domain_name not in served.hosts
        assert len(served.links) == 1

    @pytest.mark.asyncio
    async def test_the_default_limit_is_set_as_the_config_endpoint_does(self):
        fleet = Fleet(accepted_user())
        fleet.region("DE", free=1)
        with subscription_environment(fleet) as env:
            await fetch()
        env.default_limit.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_a_served_subscription_is_the_connection_a_referral_code_rewards(self):
        fleet = Fleet(accepted_user())
        fleet.region("DE", free=1)
        with subscription_environment(fleet) as env:
            await fetch()
        env.connection_reward.assert_awaited_once_with(fleet.user.uuid)

    def test_names(self):
        assert flag("de") == "🇩🇪"
        assert flag("x") == ""
        assert flag(None) == ""
        assert region_name("us") == "🇺🇸 US"


class TestXrayJson:

    @pytest.mark.asyncio
    async def test_happ_gets_an_array_of_full_configs_one_per_region(self):
        fleet = Fleet(accepted_user())
        fleet.region("DE", free=2)
        fleet.region("FI", free=1)
        with subscription_environment(fleet):
            served = await fetch(user_agent=HAPP)

        assert served.value.media_type == "application/json"
        configs = served.configs
        assert [c["remarks"] for c in configs] == ["🇩🇪 DE", "🇫🇮 FI"]
        for config in configs:
            assert {"remarks", "inbounds", "outbounds", "routing", "dns", "observatory"} <= set(config)
            assert "config_id" not in config
            assert {i["protocol"] for i in config["inbounds"]} == {"socks", "http"}
            assert {i["listen"] for i in config["inbounds"]} == {"127.0.0.1"}

    @pytest.mark.asyncio
    async def test_the_config_is_the_one_the_v3_builder_makes(self):
        """Same routing rules, balancer and outbounds as POST /v3/vpn/config for that region."""
        fleet = Fleet(accepted_user())
        region = fleet.region("DE", free=2)
        with subscription_environment(fleet):
            (config,) = (await fetch(user_agent=HAPP)).configs

        rules = config["routing"]["rules"]
        assert rules[0]["outboundTag"] == "direct_out"
        assert rules[0]["domain"] == [f"domain:{host}" for host in DIRECT_DOMAINS]
        assert rules[1] == {"type": "field", "protocol": ["bittorrent"], "outboundTag": "blackhole"}
        assert rules[2]["balancerTag"] == "main_balancer"
        (balancer,) = config["routing"]["balancers"]
        assert balancer["selector"] == ["straight_de_"]
        assert balancer["fallbackTag"] == "blackhole"

        trojan = [o for o in config["outbounds"] if o["protocol"] == "trojan"]
        passwords = {o["settings"]["servers"][0]["password"] for o in trojan}
        assert passwords == {fleet.stored[s].server.settings.trojan.password for s in region.servers}
        for outbound in trojan:
            assert outbound["tag"].startswith("straight_de_")
            assert outbound["streamSettings"]["network"] == "ws"
            assert outbound["streamSettings"]["security"] == "tls"
            assert "proxySettings" not in outbound
        assert {o["tag"] for o in config["outbounds"] if o["protocol"] != "trojan"} == {"direct_out", "blackhole"}

    @pytest.mark.asyncio
    async def test_a_caller_in_the_bridged_country_gets_the_bridge_chain(self):
        fleet = Fleet(accepted_user())
        fleet.region("DE", free=1)
        bridge = fleet.bridge(is_premium=False)
        fleet.bridge(is_premium=True)
        with subscription_environment(fleet):
            (config,) = (await fetch(user_agent=HAPP, country=BRIDGED)).configs

        by_tag = {o["tag"]: o for o in config["outbounds"]}
        bridges = [o for tag, o in by_tag.items() if tag.startswith("bridge_")]
        assert [b["settings"]["servers"][0]["address"] for b in bridges] == [bridge.server.domain_name], \
            "a free account chains through the free bridge only"
        egress = [o for tag, o in by_tag.items() if tag.startswith("proxied_de_")]
        assert len(egress) == 1
        assert egress[0]["proxySettings"] == {"tag": bridges[0]["tag"], "transportLayer": True}
        assert not [tag for tag in by_tag if tag.startswith("straight_")], "bridge only: no direct path"
        assert config["routing"]["balancers"][0]["selector"] == ["proxied_de_"]
        assert config["observatory"]["subjectSelector"] == ["proxied_de_"]

    @pytest.mark.asyncio
    async def test_a_caller_elsewhere_gets_no_bridges(self):
        fleet = Fleet(accepted_user())
        fleet.region("DE", free=1)
        fleet.bridge(is_premium=False)
        with subscription_environment(fleet):
            (config,) = (await fetch(user_agent=HAPP, country="DE")).configs
        assert not [o for o in config["outbounds"] if "proxySettings" in o]

    @pytest.mark.asyncio
    async def test_a_refresh_through_the_vpn_keeps_the_bridge_chain(self):
        """Fetched once from the bridged country; the next refresh arrives from the exit node's country."""
        fleet = Fleet(accepted_user())
        fleet.region("DE", free=1)
        fleet.bridge(is_premium=False)
        with subscription_environment(fleet):
            await fetch(user_agent=HAPP, country=BRIDGED)
            (config,) = (await fetch(user_agent=HAPP, country="DE")).configs
        assert [o for o in config["outbounds"] if "proxySettings" in o]

    @pytest.mark.asyncio
    @pytest.mark.parametrize("country,bridge,chained", [("DE", True, True), (BRIDGED, False, False)])
    async def test_the_bridge_parameter_overrides_the_location(self, country, bridge, chained):
        fleet = Fleet(accepted_user())
        fleet.region("DE", free=1)
        fleet.bridge(is_premium=False)
        with subscription_environment(fleet):
            (config,) = (await fetch(user_agent=HAPP, country=country, bridge=bridge)).configs
        assert bool([o for o in config["outbounds"] if "proxySettings" in o]) is chained

    @pytest.mark.asyncio
    async def test_any_client_gets_json_by_asking(self):
        fleet = Fleet(accepted_user())
        fleet.region("DE", free=1)
        with subscription_environment(fleet):
            served = await fetch(user_agent="v2raytun/ios", requested_format="json")
        assert served.configs[0]["remarks"] == "🇩🇪 DE"


class TestHeaders:

    @pytest.mark.asyncio
    async def test_usage_and_expiry_of_a_subscriber(self):
        until = now() + 20 * DAY
        fleet = Fleet(with_subscription(accepted_user(), until))
        fleet.region("DE", free=1)
        with subscription_environment(fleet, used=1000):
            served = await fetch()
        assert served.userinfo() == {"upload": 0, "download": 1000, "total": 0, "expire": int(until.timestamp())}

    @pytest.mark.asyncio
    async def test_usage_of_a_free_account_with_a_limit(self):
        fleet = Fleet(accepted_user())
        fleet.region("DE", free=1)
        with subscription_environment(fleet, used=300, limit=500):
            served = await fetch()
        assert served.userinfo() == {"upload": 0, "download": 300, "total": 500, "expire": 0}

    @pytest.mark.asyncio
    async def test_title_interval_and_no_caching(self):
        fleet = Fleet(accepted_user())
        fleet.region("DE", free=1)
        with subscription_environment(fleet):
            headers = (await fetch()).value.headers
        assert headers["profile-title"] == "base64:" + base64.b64encode(b"Duality VPN").decode()
        assert headers["profile-update-interval"] == "2"
        assert headers["cache-control"] == "no-store"
        assert "support-url" not in headers

    @pytest.mark.asyncio
    async def test_headers_survive_an_unavailable_usage_store(self):
        fleet = Fleet(accepted_user())
        fleet.region("DE", free=1)
        with subscription_environment(fleet):
            with patch.object(serve, "traffic_usage", new=AsyncMock(side_effect=RuntimeError("redis down"))):
                served = await fetch()
        assert served.userinfo()["download"] == 0
        assert len(served.links) == 1


class TestAccountsThatMayNotConnect:
    """A valid, empty answer rather than an error, and no credentials are touched."""

    async def assert_empty(self, fleet, user_agent, **environment):
        with subscription_environment(fleet, **environment) as env:
            served = await fetch(user_agent=user_agent)
        assert not served.response.errors
        assert not (served.configs if served.value.media_type == "application/json" else served.links)
        assert fleet.issued == []
        env.default_limit.assert_not_awaited()
        env.connection_reward.assert_not_awaited()
        assert "subscription-userinfo" in served.value.headers
        return served

    @pytest.mark.asyncio
    async def test_traffic_suspended_links(self):
        fleet = Fleet(accepted_user())
        fleet.region("DE", free=1, held=False)
        served = await self.assert_empty(fleet, "Shadowrocket/1", traffic_suspended=True, used=500, limit=500)
        assert served.value.body == ""
        assert served.links == []
        assert served.userinfo() == {"upload": 0, "download": 500, "total": 500, "expire": 0}

    @pytest.mark.asyncio
    async def test_traffic_suspended_json(self):
        fleet = Fleet(accepted_user())
        fleet.region("DE", free=1, held=False)
        served = await self.assert_empty(fleet, HAPP, traffic_suspended=True)
        assert served.configs == []

    @pytest.mark.asyncio
    async def test_banned_account(self):
        fleet = Fleet(accepted_user(is_suspended=True))
        fleet.region("DE", free=1, held=False)
        await self.assert_empty(fleet, HAPP)

    @pytest.mark.asyncio
    async def test_policies_not_accepted(self):
        user = accepted_user()
        user.legal_info.is_accepted_tos = False
        fleet = Fleet(user)
        fleet.region("DE", free=1, held=False)
        await self.assert_empty(fleet, "Shadowrocket/1")

    @pytest.mark.asyncio
    async def test_an_expired_plan_is_a_free_account_and_shows_when_it_ended(self):
        ended = now() - DAY
        fleet = Fleet(with_subscription(accepted_user(), ended))
        fleet.region("DE", free=1, premium=1)
        with subscription_environment(fleet):
            served = await fetch()
        (server,) = [s for s in fleet.servers.values() if not s.is_premium]
        assert served.hosts == {server.server.domain_name}
        assert served.userinfo()["expire"] == int(ended.timestamp())


class TestCredentialIssuingIsLazyAndBounded:
    """
    A subscription never issues on every allowed server: one per region, a
    bounded number per fetch, a bounded number at once across the service, and
    never from the access pool.
    """

    @pytest.mark.asyncio
    async def test_existing_credentials_are_all_served_and_nothing_is_issued(self):
        fleet = Fleet(accepted_user())
        fleet.region("DE", free=3)
        with subscription_environment(fleet) as env:
            served = await fetch()
        assert len(served.links) == 3
        assert fleet.issued == []
        env.lock_factory.create_lock.assert_not_called()

    @pytest.mark.asyncio
    async def test_a_new_account_gets_one_server_per_region_not_every_server(self):
        fleet = Fleet(accepted_user())
        for country in ("DE", "FI", "NL", "US"):
            fleet.region(country, free=5, held=False)
        with subscription_environment(fleet):
            served = await fetch()
            assert len(fleet.issued) == 4
            assert len(served.links) == 4
            assert {unquote(urlsplit(link).fragment)[-2:] for link in served.links} == {"DE", "FI", "NL", "US"}
            # refreshing never adds more: there is no background issuing and no growth
            for _ in range(3):
                await fetch()
            for _ in range(20):
                await asyncio.sleep(0)
            assert len(fleet.issued) == 4, "one credential per region is all a subscription ever holds"

    @pytest.mark.asyncio
    async def test_the_server_chosen_in_a_region_is_stable_for_an_account_and_spread_across_accounts(self):
        region = Fleet(accepted_user()).region("DE", free=8, held=False)
        servers = [make_server(False) for _ in range(8)]
        chosen = set()
        for _ in range(60):
            user = accepted_user(uuid=uuid4())
            first = ServeSubscriptionUseCase.server_of(user, region, servers)
            assert ServeSubscriptionUseCase.server_of(user, region, servers) is first
            chosen.add(first.uuid)
        assert len(chosen) >= 5, "accounts are not all sent to the same server"

    @pytest.mark.asyncio
    async def test_a_fetch_issues_at_most_the_budget_and_later_fetches_fill_in(self):
        fleet = Fleet(accepted_user())
        for country in ("DE", "FI", "NL", "US", "GB"):
            fleet.region(country, free=2, held=False)
        with subscription_environment(fleet, budget=2):
            assert len((await fetch()).links) == 2
            assert len(fleet.issued) == 2
            assert len((await fetch()).links) == 4
            assert len((await fetch()).links) == 5
            assert len(fleet.issued) == 5

    @pytest.mark.asyncio
    async def test_no_more_than_the_service_wide_limit_is_being_issued_at_once(self):
        """Ten credentials wanted at the same moment, three slots: three are issued, the rest wait for a refresh."""
        fleet = Fleet(accepted_user())
        for number in range(10):
            region = fleet.region(f"A{chr(65 + number)}", free=1, held=False)
            fleet.issue_delay[region.servers[0]] = 0.02
        in_flight = {"now": 0, "peak": 0}
        issue = fleet.issue

        async def counted(user, server):
            in_flight["now"] += 1
            in_flight["peak"] = max(in_flight["peak"], in_flight["now"])
            try:
                return await issue(user, server)
            finally:
                in_flight["now"] -= 1

        fleet.issue = counted
        with subscription_environment(fleet, budget=10, concurrent=3) as env:
            served = await fetch()
            assert in_flight["peak"] == 3
            assert len(fleet.issued) == 3
            assert len(served.links) == 3
            assert not [k for k in env.redis if k.startswith(issue_slots.IssueSlots.KEY)], "every slot was given back"
            await fetch()
            await fetch()
            assert len((await fetch()).links) == 10
            assert in_flight["peak"] == 3

    @pytest.mark.asyncio
    async def test_when_no_slot_is_free_the_request_serves_what_exists_and_issues_nothing(self):
        fleet = Fleet(accepted_user())
        fleet.region("DE", free=1)
        fleet.region("FI", free=1, held=False)
        with subscription_environment(fleet, concurrent=2) as env:
            env.redis[f"{issue_slots.IssueSlots.KEY}:0"] = "a"    # others are issuing
            env.redis[f"{issue_slots.IssueSlots.KEY}:1"] = "b"
            served = await fetch()
            assert not served.response.errors
            assert len(served.links) == 1
            assert fleet.issued == []
            assert (env.redis[f"{issue_slots.IssueSlots.KEY}:0"], env.redis[f"{issue_slots.IssueSlots.KEY}:1"]) == ("a", "b")

    @pytest.mark.asyncio
    async def test_nothing_is_issued_when_redis_cannot_count(self):
        with patch.object(issue_slots, "cache_storage", side_effect=ConnectionError("down")):
            assert await issue_slots.IssueSlots.take() is None
            await issue_slots.IssueSlots.give_back(issue_slots.Slot("k", "t"))   # must not raise

    @pytest.mark.asyncio
    async def test_the_access_pool_is_left_to_the_apps(self):
        fleet = Fleet(accepted_user())
        fleet.region("DE", free=1, held=False)
        with subscription_environment(fleet), patch.object(serve.Settings, "ACCESS_POOL_ENABLED", True):
            served = await fetch()    # the environment fails the test if the pool path is taken
        assert len(served.links) == 1

    @pytest.mark.asyncio
    async def test_a_bridged_config_gets_one_bridge_first(self):
        fleet = Fleet(accepted_user())
        fleet.region("DE", free=3, held=False)
        fleet.bridge(is_premium=False, held=False)
        fleet.bridge(is_premium=False, held=False)
        with subscription_environment(fleet, budget=2):
            (config,) = (await fetch(user_agent=HAPP, country=BRIDGED)).configs
            assert len(fleet.issued) == 2
            assert fleet.issued[0] in {b.uuid for b in fleet.bridges}
            assert len([o for o in config["outbounds"] if o["tag"].startswith("bridge_")]) == 1
            assert [o for o in config["outbounds"] if "proxySettings" in o]

    @pytest.mark.asyncio
    async def test_a_slow_node_does_not_hold_the_response_and_is_not_cancelled(self):
        fleet = Fleet(accepted_user())
        fast = fleet.region("DE", free=1, held=False)
        slow = fleet.region("FI", free=1, held=False).servers[0]
        fleet.issue_delay[slow] = 0.2
        with subscription_environment(fleet, timeout=0.05) as env:
            served = await fetch()
            assert len(served.links) == 1
            assert slow not in fleet.issued
            await asyncio.sleep(0.3)
            assert slow in fleet.issued, "the credential being created was finished, not abandoned"
            assert not [k for k in env.redis if k.startswith(issue_slots.IssueSlots.KEY)]

    @pytest.mark.asyncio
    async def test_a_node_that_cannot_issue_is_left_out(self):
        fleet = Fleet(accepted_user())
        fleet.region("DE", free=1, held=False)
        broken = fleet.region("FI", free=1, held=False).servers[0]
        fleet.unissuable.add(broken)
        with subscription_environment(fleet) as env:
            served = await fetch()
            assert len(served.links) == 1 and not [k for k in env.redis if k.startswith(issue_slots.IssueSlots.KEY)]

    @pytest.mark.asyncio
    async def test_a_parallel_request_of_the_same_user_serves_what_exists(self):
        class BusyLock(FakeLock):
            async def __aenter__(self):
                raise LockAcquiringError(message="busy")

        fleet = Fleet(accepted_user())
        fleet.region("DE", free=1)
        fleet.region("FI", free=1, held=False)
        with subscription_environment(fleet, lock=BusyLock()):
            served = await fetch()
        assert not served.response.errors
        assert len(served.links) == 1
        assert fleet.issued == []


class TestNoSecondCredentialOnANode:
    """issue_access (shared with the apps' config endpoints) looks again under the node's lock."""

    @pytest.mark.asyncio
    async def test_a_second_request_for_the_same_user_and_node_reuses_the_first_credential(self):
        from usecases.api.vpn.v2.get_config import usecase as v2
        user, server = accepted_user(), make_server(False)
        stored = []

        async def existing(user=None, server=None):
            await asyncio.sleep(0)
            return stored[0] if stored else None

        adapter = MagicMock()
        adapter.return_value.issue_access = AsyncMock(side_effect=lambda for_: make_access(for_.uuid, server))
        storage = MagicMock(create=AsyncMock(side_effect=lambda access: stored.append(access)))

        class Serial(FakeLock):
            gate = asyncio.Lock()

            async def __aenter__(self):
                await self.gate.acquire()
                return self

            async def __aexit__(self, *args):
                self.gate.release()

        factory = MagicMock(create_lock=MagicMock(side_effect=lambda **kwargs: Serial()))
        with patch.object(v2, "VPNXRAYDualityAdapter", adapter), \
                patch.object(v2, "get_vpn_access_storage", return_value=storage), \
                patch.object(v2, "DMELock", factory), \
                patch.object(v2.VPNGetVPNConfigV2UseCase, "get_existing_access", new=existing):
            results = await asyncio.gather(*[v2.VPNGetVPNConfigV2UseCase.issue_access(user, server) for _ in range(5)])

        adapter.return_value.issue_access.assert_awaited_once()
        assert len(stored) == 1 and all(r is stored[0] for r in results)


class TestXrayCoreAcceptsTheConfigs:
    """Runs only where an `xray` binary is installed (not in CI): `xray run -test` parses, starts nothing."""

    @pytest.mark.asyncio
    @pytest.mark.skipif(__import__("shutil").which("xray") is None, reason="no xray binary on this machine")
    @pytest.mark.parametrize("country", ["DE", BRIDGED])
    async def test_xray_core_accepts_a_served_config(self, country, tmp_path):
        import subprocess
        fleet = Fleet(accepted_user())
        fleet.region("DE", free=2)
        fleet.bridge(is_premium=False)
        with subscription_environment(fleet):
            (config,) = (await fetch(user_agent=HAPP, country=country)).configs
        path = tmp_path / "config.json"
        path.write_text(json.dumps(config, ensure_ascii=False), encoding="utf-8")
        result = subprocess.run(["xray", "run", "-test", "-c", str(path)], capture_output=True, text=True, timeout=30)
        assert result.returncode == 0 and "Configuration OK" in result.stdout, result.stdout + result.stderr


class TestIssueSlotsAgainstRealRedis:

    @staticmethod
    def redis(url):
        from redis.asyncio import Redis
        return Redis.from_url(url)

    @needs_redis
    @pytest.mark.asyncio
    async def test_a_slot_left_by_a_killed_process_frees_itself_under_steady_traffic(self, redis_url):  # noqa: F811
        from usecases.api.vpn.subscription import issue_slots
        redis = self.redis(redis_url)
        with patch.object(issue_slots, "cache_storage", return_value=redis), \
                patch.object(issue_slots.Settings, "SUBSCRIPTION_MAX_CONCURRENT_ISSUES", 2), \
                patch.object(issue_slots.IssueSlots, "SELF_HEAL_SECONDS", 1):
            leaked = await issue_slots.IssueSlots.take()          # never given back
            assert leaked is not None
            for _ in range(5):                              # steady traffic does not keep it alive
                slot = await issue_slots.IssueSlots.take()
                await issue_slots.IssueSlots.give_back(slot)
                await asyncio.sleep(0.25)
            assert await redis.exists(leaked[0]) == 0
            both = [await issue_slots.IssueSlots.take(), await issue_slots.IssueSlots.take()]
            assert all(both), "the cap is back to two free slots"
        await redis.close()

    @needs_redis
    @pytest.mark.asyncio
    async def test_a_late_give_back_never_frees_another_holders_slot_or_lifts_the_cap(self, redis_url):  # noqa: F811
        from usecases.api.vpn.subscription import issue_slots
        redis = self.redis(redis_url)
        with patch.object(issue_slots, "cache_storage", return_value=redis), \
                patch.object(issue_slots.Settings, "SUBSCRIPTION_MAX_CONCURRENT_ISSUES", 1), \
                patch.object(issue_slots.IssueSlots, "SELF_HEAL_SECONDS", 1):
            slow = await issue_slots.IssueSlots.take()
            await asyncio.sleep(1.2)                         # its slot expired
            fresh = await issue_slots.IssueSlots.take()
            assert fresh is not None
            assert fresh[0] == slow[0]
            await issue_slots.IssueSlots.give_back(slow)           # late: must not free fresh's slot
            assert await issue_slots.IssueSlots.take() is None, "the cap of one still holds"
            await issue_slots.IssueSlots.give_back(fresh)
            assert await issue_slots.IssueSlots.take() is not None
            keys = await redis.keys(f"{issue_slots.IssueSlots.KEY}*")
            ttls = [await redis.ttl(k) for k in keys]
            assert len(keys) == 1 and all(t > 0 for t in ttls)
        await redis.close()
