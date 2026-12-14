"""
The subscription token, what the Mini App and the bot read about a subscription,
rotation, and the HTTP surface of the three endpoints.
"""
from contextlib import ExitStack, contextmanager
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

import pytest


from tests.fakes.catalog import STARS_PRODUCT
from tests.telegram.telegram_fakes import FakePaymentStore, make_charge, telegram_user, with_subscription
from tests.fakes.accounts import FakeAccountStore
from application.web.endpoints import subscription as subscription_endpoints
from interfaces.vpn.access_revocation import RevocationResult
from sdk.security.rate_limiter import RateLimitExceeded, subscription_token_key
from sdk.usecase.use_case import BaseUseCaseResponse
from sdk.web.middleware import loggable_path
from settings import Settings
from usecases.api.auth.base import BaseAuthUseCase
from usecases.api.vpn.subscription import info, token as token_module
from usecases.api.vpn.subscription.info import GetSubscriptionInfoUseCase, RotateSubscriptionUseCase
from usecases.api.vpn.subscription.models import (
    GetSubscriptionInfoRequest, RotateSubscriptionRequest, SubscriptionContent,
)
from usecases.api.vpn.subscription.token import TOKEN_PATTERN, SubscriptionToken
from tests.telegram.telegram_fakes import DAY, access_token, now


GB = 1024 ** 3


@contextmanager
def account_environment(user, used: int = 0, limit: int | None = None, revocation=None, charges=()):
    store = FakeAccountStore(user)
    stars_payments = FakePaymentStore()
    for charge in charges:
        stars_payments.docs[charge.telegram_payment_charge_id] = charge.serialize()
    from usecases.api.vpn.subscription.usage import TrafficUsage
    usage = TrafficUsage(used=used, limit=limit, next_reset=None)
    traffic = MagicMock()
    traffic.return_value.is_suspended = AsyncMock(return_value=False)
    revoker = MagicMock()
    revoker.return_value.revoke = AsyncMock(return_value=revocation or RevocationResult(revoked=3, failed=0))
    with ExitStack() as stack:
        stack.enter_context(patch.object(token_module, "get_user_storage", return_value=store))
        stack.enter_context(patch("usecases.storage.shortcuts.get_user_storage", return_value=store))
        stack.enter_context(patch("usecases.api.auth.base.get_user_storage", return_value=store))
        stack.enter_context(patch("usecases.api.auth.telegram_auth.base.get_user_storage", return_value=store))
        stack.enter_context(patch("usecases.api.profile.base.get_user_storage", return_value=store))
        stack.enter_context(patch.object(info, "traffic_usage", new=AsyncMock(return_value=usage)))
        stack.enter_context(patch.object(info, "UserTrafficInterface", traffic))
        stack.enter_context(patch.object(info, "UserAccessRevocation", revoker))
        stack.enter_context(patch.object(Settings, "SUBSCRIPTION_BASE_URL", "https://api.example.test/"))
        stack.enter_context(patch("usecases.api.subscription.telegram_stars.payments.get_telegram_stars_payment_storage",
                                  return_value=stars_payments))
        yield MagicMock(store=store, revoker=revoker)


class TestToken:

    def test_a_token_is_long_random_and_url_safe(self):
        tokens = {SubscriptionToken.new() for _ in range(50)}
        assert len(tokens) == 50
        assert all(TOKEN_PATTERN.fullmatch(t) and len(t) >= 43 for t in tokens)

    @pytest.mark.asyncio
    @pytest.mark.parametrize("candidate", ["", "short", "a" * 31, "a" * 65, "../../etc/passwd" + "a" * 30, "a b" * 15])
    async def test_a_malformed_token_is_refused_without_a_lookup(self, candidate):
        storage = MagicMock(get_single=AsyncMock())
        with patch.object(token_module, "get_user_storage", return_value=storage):
            assert await SubscriptionToken.find_user(candidate) is None
        storage.get_single.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_a_token_finds_only_an_active_account(self):
        storage = MagicMock(get_single=AsyncMock(return_value=None))
        with patch.object(token_module, "get_user_storage", return_value=storage):
            await SubscriptionToken.find_user("a" * 43)
        query = storage.get_single.await_args.kwargs["spec"].build_query()["$and"]
        assert {"subscription_token": "a" * 43} in query
        assert {"is_active": True} in query

    @pytest.mark.asyncio
    async def test_the_first_request_creates_the_token_and_later_ones_keep_it(self):
        with account_environment(telegram_user()) as env:
            first = await SubscriptionToken.ensure(env.store.user)
            assert TOKEN_PATTERN.fullmatch(first)
            assert env.store.user.subscription_token == first
            writes = env.store.writes
            assert await SubscriptionToken.ensure(env.store.user) == first
            assert env.store.writes == writes

    @pytest.mark.asyncio
    async def test_the_token_is_written_only_where_there_is_none(self):
        """Two parallel first requests: the second write must not replace the first token."""
        read_before = telegram_user()
        with account_environment(read_before) as env:
            env.store.doc["subscription_token"] = "t" * 43
            token = await SubscriptionToken.ensure(read_before)
        assert token == "t" * 43
        assert env.store.user.subscription_token == "t" * 43

    def test_the_url(self):
        with patch.object(Settings, "SUBSCRIPTION_BASE_URL", "https://api.example.test/"):
            assert SubscriptionToken.url("abc") == "https://api.example.test/v1/sub/abc"
            assert SubscriptionToken.url("abc", xray_json=True) == "https://api.example.test/v1/sub/abc?format=json"

    def test_the_url_falls_back_to_the_environments_host(self):
        with patch.object(Settings, "SUBSCRIPTION_BASE_URL", ""), \
                patch.object(Settings, "CONFIRMATION_BASE_URL", "t.example.test"):
            assert SubscriptionToken.url("abc") == "https://t.example.test/v1/sub/abc"
        with patch.object(Settings, "SUBSCRIPTION_BASE_URL", ""), patch.object(Settings, "CONFIRMATION_BASE_URL", ""):
            assert SubscriptionToken.url("abc") == f"https://{Settings.APP_DOMAIN}/v1/sub/abc"


class TestInfo:

    @pytest.mark.asyncio
    async def test_a_free_account(self):
        with account_environment(telegram_user(), used=200, limit=500) as env:
            value = (await GetSubscriptionInfoUseCase().execute(
                GetSubscriptionInfoRequest(token=access_token(env.store.user))
            )).value

        assert value.plan.is_premium is False
        assert value.plan.source == "free"
        assert value.plan.active_until is None
        assert value.plan.will_renew is False
        assert (value.usage.current_usage, value.usage.max_usage, value.usage.is_suspended) == (200, 500, False)
        token = env.store.user.subscription_token
        assert value.subscription_url == f"https://api.example.test/v1/sub/{token}"
        assert value.subscription_url_xray_json == f"https://api.example.test/v1/sub/{token}?format=json"

    @pytest.mark.asyncio
    async def test_a_subscriber(self):
        until = now() + 30 * DAY
        with account_environment(with_subscription(telegram_user(), until, level="premium"), used=5 * GB) as env:
            value = (await GetSubscriptionInfoUseCase().execute(
                GetSubscriptionInfoRequest(token=access_token(env.store.user))
            )).value

        assert value.plan.is_premium
        assert value.plan.source == "store"
        assert value.plan.access_level_id == "premium"
        assert abs((value.plan.active_until - until.replace(tzinfo=None)).total_seconds()) < 1
        assert value.plan.will_renew is False
        assert "telegram_paid_until" not in value.plan.model_dump()
        assert (value.usage.current_usage, value.usage.max_usage) == (5 * GB, None)

    @staticmethod
    def stars_period(until, renews=True, level_product=STARS_PRODUCT.id):
        return make_charge(
            "stx-1", product_id=level_product, adapty_purchase_type="subscription", access_until=until, renews=renews,
        )

    @pytest.mark.asyncio
    @pytest.mark.parametrize("renews", [True, False])
    async def test_a_telegram_stars_subscription_says_so_and_whether_it_renews(self, renews):
        until = now() + 30 * DAY
        with account_environment(with_subscription(telegram_user(), until),
                                 charges=[self.stars_period(until, renews)]) as env:
            value = (await GetSubscriptionInfoUseCase().execute(
                GetSubscriptionInfoRequest(token=access_token(env.store.user))
            )).value
        assert (value.plan.source, value.plan.will_renew) == ("telegram_stars", renews)

    @pytest.mark.asyncio
    async def test_a_renewing_stars_plan_shows_its_paid_end_not_the_renewal_grace(self):
        from usecases.api.subscription.adapty_purchase import RENEWAL_GRACE
        paid_until = (now() + 30 * DAY).replace(microsecond=0)
        with account_environment(with_subscription(telegram_user(), paid_until + RENEWAL_GRACE),
                                 charges=[self.stars_period(paid_until, True)]) as env:
            value = (await GetSubscriptionInfoUseCase().execute(
                GetSubscriptionInfoRequest(token=access_token(env.store.user))
            )).value
        assert value.plan.source == "telegram_stars"
        assert value.plan.active_until.replace(microsecond=0) == paid_until.replace(tzinfo=None)

    @pytest.mark.asyncio
    async def test_an_app_store_subscription_after_an_old_stars_period_is_a_store_plan(self):
        app_store_until = now() + 300 * DAY
        with account_environment(with_subscription(telegram_user(), app_store_until, level="premium"),
                                 charges=[self.stars_period(now() - 5 * DAY)]) as env:
            value = (await GetSubscriptionInfoUseCase().execute(
                GetSubscriptionInfoRequest(token=access_token(env.store.user))
            )).value
        assert (value.plan.source, value.plan.will_renew) == ("store", False)

    @pytest.mark.asyncio
    async def test_an_expired_subscription_reads_as_free(self):
        with account_environment(with_subscription(telegram_user(), now() - DAY)) as env:
            value = (await GetSubscriptionInfoUseCase().execute(
                GetSubscriptionInfoRequest(token=access_token(env.store.user))
            )).value
        assert value.plan.is_premium is False
        assert value.plan.source == "free"
        assert value.plan.active_until is None

    @pytest.mark.asyncio
    async def test_an_account_that_is_gone_is_not_found(self):
        with account_environment(telegram_user()) as env:
            token = access_token(env.store.user)
            env.store.doc = None
            response = await GetSubscriptionInfoUseCase().execute(GetSubscriptionInfoRequest(token=token))
            assert response.errors[0].status == 404


class TestRotate:

    @pytest.mark.asyncio
    async def test_rotation_replaces_the_url_and_revokes_every_node_credential(self):
        user = telegram_user()
        user.subscription_token = "o" * 43
        with account_environment(user) as env:
            value = (await RotateSubscriptionUseCase().execute(
                RotateSubscriptionRequest(token=access_token(user))
            )).value

            new = env.store.user.subscription_token
            assert new != "o" * 43
            assert TOKEN_PATTERN.fullmatch(new)
            assert value.subscription_url.endswith(new)
            env.revoker.assert_called_once_with(user.uuid)
            env.revoker.return_value.revoke.assert_awaited_once_with()
            assert (value.credentials_revoked, value.credentials_not_revoked) == (3, 0)

    @pytest.mark.asyncio
    async def test_rotation_reports_credentials_a_node_did_not_remove(self):
        user = telegram_user()
        user.subscription_token = "o" * 43
        with account_environment(user, revocation=RevocationResult(revoked=1, failed=2)) as env:
            response = await RotateSubscriptionUseCase().execute(RotateSubscriptionRequest(token=access_token(user)))
            assert not response.errors
            assert response.value.credentials_not_revoked == 2
            assert env.store.user.subscription_token != "o" * 43


@pytest.fixture
def known_token():
    """The endpoint's own steps before the use case: the token is found, the subscription counted."""
    user = telegram_user()
    with patch.object(subscription_endpoints.SubscriptionToken, "find_user", new=AsyncMock(return_value=user)) as find, \
            patch.object(subscription_endpoints.subscription_token_rate_limiter, "hit", new=AsyncMock()) as hit, \
            patch.object(subscription_endpoints.subscription_rate_limiter, "hit", new=AsyncMock()):
        yield MagicMock(user=user, find_user=find, hit=hit)


def served(body: str = "dHJvamFu", media_type: str = "text/plain; charset=utf-8") -> BaseUseCaseResponse:
    return BaseUseCaseResponse(SubscriptionContent(
        body=body, media_type=media_type,
        headers={"subscription-userinfo": "upload=0; download=1; total=2; expire=3", "profile-update-interval": "2"},
    ))


class TestEndpoints:

    def test_the_subscription_needs_no_login_and_answers_like_a_subscription(self, client, known_token):
        with patch.object(subscription_endpoints.ServeSubscriptionUseCase, "execute",
                          new=AsyncMock(return_value=served())) as execute:
            response = client.get(f"/v1/sub/{'a' * 43}?format=json&bridge=true", headers={"User-Agent": "Happ/1.70.0"})

        assert response.status_code == 200
        assert response.text == "dHJvamFu"
        assert response.headers["content-type"].startswith("text/plain")
        assert response.headers["subscription-userinfo"] == "upload=0; download=1; total=2; expire=3"
        assert response.headers["profile-update-interval"] == "2"
        request = execute.await_args.args[0]
        assert request.requested_format == "json"
        assert request.bridge is True
        assert request.user_agent == "Happ/1.70.0"
        assert request.location is not None
        assert request.user is known_token.user, "resolved once, by the endpoint"
        known_token.hit.assert_awaited_once_with(subscription_token_key("a" * 43))

    def test_an_unknown_token_is_a_bare_404_and_is_not_counted_against_any_subscription(self, client, known_token):
        known_token.find_user.return_value = None
        with patch.object(subscription_endpoints.ServeSubscriptionUseCase, "execute", new=AsyncMock()) as execute:
            response = client.get(f"/v1/sub/{'b' * 43}")
        assert response.status_code == 404
        assert response.text == ""
        known_token.hit.assert_not_awaited()
        execute.assert_not_awaited()

    def test_a_subscription_refreshed_in_a_loop_gets_a_bare_429_with_retry_after(self, client, known_token):
        known_token.hit.side_effect = RateLimitExceeded(retry_after=17)
        with patch.object(subscription_endpoints.ServeSubscriptionUseCase, "execute", new=AsyncMock()) as execute:
            response = client.get(f"/v1/sub/{'a' * 43}")
        assert response.status_code == 429
        assert response.text == ""
        assert response.headers["retry-after"] == "17"
        assert response.headers["cache-control"] == "no-store"
        execute.assert_not_awaited()

    def test_an_internal_failure_is_a_bare_503_that_tells_nothing(self, client, known_token):
        failed = BaseUseCaseResponse.build_from_exception(RuntimeError("mongo: connection refused to 10.0.0.5"))
        with patch.object(subscription_endpoints.ServeSubscriptionUseCase, "execute", new=AsyncMock(return_value=failed)):
            response = client.get(f"/v1/sub/{'b' * 43}")
        assert response.status_code == 503
        assert response.text == ""
        assert response.headers["cache-control"] == "no-store"

    @pytest.mark.parametrize("method,path", [
        ("get", "/v1/profile/subscription"),
        ("post", "/v1/profile/subscription/rotate"),
    ])
    def test_the_accounts_own_endpoints_need_its_access_token(self, client, method, path):
        assert getattr(client, method)(path).status_code == 401
        assert getattr(client, method)(path, headers={"Authorization": "Bearer not-a-jwt"}).status_code == 401

    def test_rotation_needs_the_write_scope(self, client):
        import jwt
        from time import time
        read_only = jwt.encode(
            {"user_id": str(uuid4()), "scopes": ["profile.read"], "exp": time() + 60}, Settings.JWT_SECRET, "HS256"
        )
        response = client.post("/v1/profile/subscription/rotate", headers={"Authorization": f"Bearer {read_only}"})
        assert response.status_code == 403

    def test_the_mini_app_reads_its_own_subscription(self, client):
        user = telegram_user()
        jwt_token = BaseAuthUseCase.create_access_token(user.uuid, BaseAuthUseCase().user_granted_scopes)
        with account_environment(user):
            response = client.get("/v1/profile/subscription", headers={"Authorization": f"Bearer {jwt_token}"})
        data = response.json()["data"]
        assert response.status_code == 200
        assert data["user_id"] == str(user.uuid)
        assert data["subscription_url"].startswith("https://api.example.test/v1/sub/")


class TestTheTokenStaysOutOfLogsAndKeys:

    def test_the_access_log_does_not_get_the_token(self):
        assert loggable_path("/v1/sub/" + "s" * 43) == "/v1/sub/***"
        assert loggable_path("/v1/profile/subscription") == "/v1/profile/subscription"
        assert loggable_path("/v3/vpn/config") == "/v3/vpn/config"

    def test_the_rate_limit_counter_is_keyed_by_a_digest_of_the_token(self):
        key = subscription_token_key("s" * 43)
        assert "s" * 10 not in key
        assert len(key) == 32
        assert subscription_token_key("t" * 43) != key

    def test_the_address_limit_guards_the_subscription_endpoint(self):
        from sdk.security.rate_limiter import subscription_rate_limiter
        (route,) = subscription_endpoints.router_v1.routes
        assert subscription_rate_limiter in [d.call for d in route.dependant.dependencies]

    def test_the_address_limit_is_keyed_by_the_address_the_proxy_set_not_by_what_the_client_sent(self):
        """nginx appends to X-Forwarded-For; its first value is the client's own claim."""
        from sdk.security.rate_limiter import subscription_rate_limiter
        request = MagicMock()
        request.headers = {"X-Forwarded-For": "1.2.3.4, 203.0.113.9", "X-Real-IP": "203.0.113.9"}
        assert subscription_rate_limiter.key_func(request) == "203.0.113.9"
        request.headers = {}
        request.client.host = "198.51.100.1"
        assert subscription_rate_limiter.key_func(request) == "198.51.100.1"

    @pytest.mark.asyncio
    async def test_the_address_limit_counts_while_the_global_switch_is_off(self):
        from sdk.security import rate_limiter
        redis = AsyncMock()
        redis.eval.return_value = [31, 20]
        request = MagicMock()
        request.headers = {"X-Real-IP": "203.0.113.9"}
        with patch.object(rate_limiter, "cache_storage", return_value=redis), \
                patch.object(rate_limiter.Settings, "RATE_LIMIT_ENABLED", False):
            with pytest.raises(RateLimitExceeded):
                await rate_limiter.subscription_rate_limiter(request)

    @pytest.mark.asyncio
    async def test_the_token_limit_counts_while_the_global_switch_is_off(self):
        from sdk.security import rate_limiter
        redis = AsyncMock()
        redis.eval.return_value = [rate_limiter.subscription_token_rate_limiter.requests + 1, 20]
        request = MagicMock()
        request.headers = {"X-Real-IP": "203.0.113.9"}
        with patch.object(rate_limiter, "cache_storage", return_value=redis), \
                patch.object(rate_limiter.Settings, "RATE_LIMIT_ENABLED", False):
            with pytest.raises(RateLimitExceeded):
                await rate_limiter.subscription_token_rate_limiter(request)

    @pytest.mark.asyncio
    async def test_the_token_limit_lets_the_request_through_when_redis_is_down(self):
        from sdk.security import rate_limiter
        redis = AsyncMock()
        redis.eval.side_effect = ConnectionError("redis down")
        with patch.object(rate_limiter, "cache_storage", return_value=redis):
            await rate_limiter.subscription_token_rate_limiter.hit(subscription_token_key("s" * 43))
        redis.eval.assert_awaited_once()

    def test_the_subscription_token_index_is_unique_where_a_token_is_set(self):
        from application.setup import indexes
        index = {i.name: i for i in indexes.INDEXES}["subscription_token_unique"]
        assert index.collection == "users"
        assert index.keys == (("subscription_token", 1),)
        assert index.options == {"unique": True, "partialFilterExpression": {"subscription_token": {"$gt": ""}}}
