"""
The Stars invoice link for the Mini App, the invoice payload that ties a payment
to an account and a product, and the acquisition source of an account.
"""
import json
from unittest.mock import AsyncMock, patch
from uuid import UUID, uuid4

import httpx
import pytest


from tests.fakes.catalog import BASIC_YEAR, PREMIUM_MONTH, PREMIUM_YEAR, SMALL_PACKAGE, STARS_PRODUCT
from tests.telegram.telegram_fakes import (
    BOT_TOKEN,
    STARS_PRICE,
    STARS_PRICES,
    TELEGRAM_ID,
    FakeUserStorage,
    make_init_data,
    stars_catalog,
    stars_environment,
    telegram_user,
    with_subscription,
)
from tests.fakes.accounts import FakeAccountStore
from adapters.telegram.customer_bot import TelegramCustomerBotClient, TelegramDeliveryError
from tests.fakes.accounts import Accounts
from application.web.endpoints import telegram as telegram_endpoints
from model.account.account import ProfileTier, valid_signup_source
from model.payments.telegram_stars import StarsPaymentStatus
from sdk.security.telegram import TelegramInitDataError, read_init_data
from sdk.usecase.use_case import BaseUseCaseResponse
from settings import Settings
from tests.telegram.bot_fakes import telegram_account, telegram_environment
from usecases.api.auth.base import BaseAuthUseCase
from usecases.api.auth.telegram_auth.request import EnsureTelegramAccountRequest, TelegramLoginRequest
from usecases.api.auth.telegram_auth.response import TelegramLoginResponse
from usecases.api.auth.telegram_auth.usecase import EnsureTelegramAccountUseCase, TelegramLoginUseCase
from usecases.api.profile.get.response import GetProfileResponse
from usecases.api.subscription.telegram_stars.models import (
    CreateStarsInvoiceResponse, GrantStarsPaymentRequest, PrecheckStarsPaymentRequest,
)
from usecases.api.subscription.telegram_stars.payload import InvoicePayload
from usecases.api.subscription.telegram_stars.grant import GrantStarsPaymentUseCase
from usecases.api.subscription.telegram_stars.purchase import CreateStarsInvoiceUseCase, PrecheckStarsPaymentUseCase
from tests.telegram.bot_fakes import LINK, create_invoice, invoice_client
from tests.telegram.telegram_fakes import DAY, now


class TestPayload:

    def test_format(self):
        user_id = UUID("0b0e7a5c-9d3f-4c1e-8a2b-6d7e9f001122")
        expected = f"dv1:{STARS_PRODUCT.id}:0b0e7a5c9d3f4c1e8a2b6d7e9f001122"
        assert str(InvoicePayload(STARS_PRODUCT.id, user_id)) == expected

    def test_what_is_built_is_what_is_parsed(self):
        payload = InvoicePayload(PREMIUM_YEAR.id, uuid4())
        assert InvoicePayload.parse(str(payload)) == payload

    @pytest.mark.parametrize("text", [
        None, "", STARS_PRODUCT.id, f"dv1:{STARS_PRODUCT.id}", f"dv2:{STARS_PRODUCT.id}:" + "a" * 32,
        f"dv1:{STARS_PRODUCT.id}:" + "a" * 31, f"dv1:{STARS_PRODUCT.id}:" + "G" * 32, "dv1:Basic:" + "a" * 32,
        f"dv1:{STARS_PRODUCT.id}:" + "a" * 32 + ":x", f" dv1:{STARS_PRODUCT.id}:" + "a" * 32,
        f"dv1:{STARS_PRODUCT.id}:0b0e7a5c-9d3f-4c1e-8a2b-6d7e9f001122",
    ])
    def test_anything_else_is_not_a_payload(self, text):
        assert InvoicePayload.parse(text) is None

    def test_every_sold_product_fits_telegrams_payload_limit(self):
        for product in stars_catalog().get_telegram_stars_products():
            payload = str(InvoicePayload(product.config_product_id, uuid4()))
            assert 1 <= len(payload.encode("utf-8")) <= 128  # Telegram's limit
            assert InvoicePayload.parse(payload).product_id == product.config_product_id


class TestPayloadIsValidatedByPrecheckAndPayments:

    @staticmethod
    async def precheck(**fields):
        request = PrecheckStarsPaymentRequest(**{"telegram_id": TELEGRAM_ID, "total_amount": STARS_PRICE, **fields})
        return (await PrecheckStarsPaymentUseCase().execute(request)).value

    @staticmethod
    async def grant(**fields):
        return await GrantStarsPaymentUseCase().execute(GrantStarsPaymentRequest(**{
            "telegram_id": TELEGRAM_ID, "total_amount": STARS_PRICE, "telegram_payment_charge_id": "c1", **fields,
        }))

    @pytest.mark.asyncio
    async def test_the_accounts_own_payload_passes_precheck_and_is_granted(self):
        with stars_environment(telegram_user()) as env:
            payload = str(InvoicePayload(STARS_PRODUCT.id, env.user.uuid))
            assert (await self.precheck(invoice_payload=payload)).ok is True
            response = await self.grant(invoice_payload=payload)

            assert not response.errors, response.errors
            assert env.adapty.calls[0]["store_product_id"] == STARS_PRODUCT.stores.custom_store
            (payment,) = env.payments.all()
            assert (payment.product_id, payment.invoice_payload) == (STARS_PRODUCT.id, payload)
            assert payment.status == StarsPaymentStatus.APPLIED

    @pytest.mark.asyncio
    async def test_an_invoice_made_for_another_account_is_refused_before_the_charge(self):
        with stars_environment(telegram_user()):
            answer = await self.precheck(invoice_payload=str(InvoicePayload(STARS_PRODUCT.id, uuid4())))
            assert (answer.ok, answer.reason) == (False, "payload_mismatch")
            assert answer.message

    @pytest.mark.asyncio
    async def test_a_payment_for_another_accounts_invoice_is_recorded_and_not_granted(self):
        with stars_environment(telegram_user()) as env:
            response = await self.grant(invoice_payload=str(InvoicePayload(STARS_PRODUCT.id, uuid4())))
            assert response.errors[0].status == 409
            assert response.errors[0].data["reason"] == "payload_mismatch"
            assert env.payments.all()[0].status == StarsPaymentStatus.REFUNDED
            assert env.user.tier.tier == ProfileTier.FREE

    @pytest.mark.asyncio
    @pytest.mark.parametrize("fields,reason", [
        ({"invoice_payload": STARS_PRODUCT.id}, "invalid_payload"),
        ({"invoice_payload": ""}, "invalid_payload"),
        ({"invoice_payload": f"OWN:{PREMIUM_MONTH.id}"}, "unknown_product"),
        ({"invoice_payload": f"OWN:{STARS_PRODUCT.id}", "total_amount": STARS_PRICE - 1}, "amount_mismatch"),
        ({"invoice_payload": f"OWN:{BASIC_YEAR.id}", "total_amount": STARS_PRICES[BASIC_YEAR.id]}, "unknown_product"),
    ])
    async def test_what_precheck_refuses(self, fields, reason):
        fields = dict(fields)
        with stars_environment(telegram_user()) as env:
            if str(fields.get("invoice_payload", "")).startswith("OWN:"):
                fields = {**fields, "invoice_payload": str(InvoicePayload(fields["invoice_payload"][4:], env.user.uuid))}
            assert (await self.precheck(**fields)).reason == reason



class TestInvoiceLink:

    @pytest.mark.asyncio
    async def test_a_free_account_gets_a_subscription_link_for_the_catalogue_price(self):
        with stars_environment(telegram_user()) as env:
            response, client = await create_invoice(env, STARS_PRODUCT.id)

            assert not response.errors, response.errors
            assert (response.value.ok, response.value.invoice_link) == (True, LINK)
            assert response.value.reason is None
            assert response.value.message is None
            client.assert_called_once_with(bot_token=BOT_TOKEN)
            call = client.return_value.create_invoice_link.await_args.kwargs
            assert call["price_stars"] == STARS_PRICES[STARS_PRODUCT.id] == STARS_PRICE
            assert call["subscription_period"] == 2592000, "Telegram's only subscription period: 30 days"
            sold = InvoicePayload.parse(call["payload"])
            assert (sold.product_id, sold.user_id) == (STARS_PRODUCT.id, env.user.uuid)
            assert call["payload"].startswith("dv2:") and len(sold.nonce) == 16, "one nonce per subscription"
            assert len(call["payload"].encode()) <= 128
            client.return_value.close.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_the_payload_of_the_invoice_is_accepted_by_precheck_and_payments(self):
        """The whole loop: the payload the backend puts into the invoice comes back with the payment."""
        with stars_environment(telegram_user()) as env:
            _, client = await create_invoice(env, STARS_PRODUCT.id)
            payload = client.return_value.create_invoice_link.await_args.kwargs["payload"]

            precheck = await PrecheckStarsPaymentUseCase().execute(PrecheckStarsPaymentRequest(
                telegram_id=TELEGRAM_ID, invoice_payload=payload, total_amount=STARS_PRICE,
            ))
            assert precheck.value.ok is True
            paid = await GrantStarsPaymentUseCase().execute(GrantStarsPaymentRequest(
                telegram_id=TELEGRAM_ID, invoice_payload=payload, total_amount=STARS_PRICE,
                telegram_payment_charge_id="c9",
                is_recurring=True, is_first_recurring=True,
            ))
            assert not paid.errors
            assert paid.value.pending is False
            assert env.adapty.calls[0]["store_product_id"] == STARS_PRODUCT.stores.custom_store

    @pytest.mark.asyncio
    @pytest.mark.parametrize("language,title,word", [
        ("ru", "Duality VPN Basic, на месяц", "Продлевается каждые 30 дней"),
        ("en", "Duality VPN Basic, monthly", "Renews every 30 days"),
        ("de", "Duality VPN Basic, monthly", "Renews every 30 days"),
    ])
    async def test_title_and_description_are_in_the_users_language_and_within_telegrams_limits(self, language, title, word):
        user = telegram_user()
        user.language_code = language
        with stars_environment(user) as env:
            _, client = await create_invoice(env, STARS_PRODUCT.id)
        call = client.return_value.create_invoice_link.await_args.kwargs
        assert call["title"] == title == call["price_label"]
        assert word in call["description"]
        assert 1 <= len(call["title"]) <= 32
        assert 1 <= len(call["description"]) <= 255

    def test_every_products_texts_fit_in_both_languages(self):
        for product in stars_catalog().get_telegram_stars_products():
            for language in ("en", "ru"):
                title, description = CreateStarsInvoiceUseCase.invoice_texts(product, language)
                full_title, _ = CreateStarsInvoiceUseCase.invoice_texts.__func__(
                    type("Unlimited", (CreateStarsInvoiceUseCase,), {"MAX_TITLE": 999}), product, language
                )
                assert title == full_title, "the title is not cut"
                assert len(description) <= 255

    async def assert_refused(self, user, reason: str, product_id: str = STARS_PRODUCT.id, word: str | None = None):
        with stars_environment(user) as env:
            response, client = await create_invoice(env, product_id)
        assert not response.errors
        value = response.value
        assert (value.ok, value.reason, value.invoice_link) == (False, reason, None)
        assert value.message
        if word:
            assert word in value.message
        client.assert_not_called()

    @pytest.mark.asyncio
    async def test_refused_like_precheck_for_a_store_subscriber(self):
        user = telegram_user(tier=ProfileTier.SUBSCRIPTION, active_until=now() + DAY, access_level_id="basic")
        await self.assert_refused(user, "already_subscribed", word="подписка")

    @pytest.mark.asyncio
    async def test_refused_for_lifetime(self):
        await self.assert_refused(telegram_user(tier=ProfileTier.LIFETIME), "lifetime")

    @pytest.mark.asyncio
    async def test_refused_until_the_policies_are_accepted(self):
        user = telegram_user()
        user.legal_info.is_accepted_privacy_policy = False
        await self.assert_refused(user, "policies_not_accepted")

    @pytest.mark.asyncio
    async def test_refused_for_a_banned_account(self):
        await self.assert_refused(telegram_user(is_suspended=True), "account_suspended")

    @pytest.mark.asyncio
    @pytest.mark.parametrize("product_id", [PREMIUM_MONTH.id, SMALL_PACKAGE.id, "nope"])
    async def test_refused_for_a_product_not_sold_for_stars(self, product_id):
        await self.assert_refused(telegram_user(), "unknown_product", product_id=product_id)

    @pytest.mark.asyncio
    async def test_refused_for_an_account_without_a_telegram_identity(self):
        await self.assert_refused(Accounts.with_tier(), "no_account")

    @pytest.mark.asyncio
    async def test_an_account_whose_subscription_ended_may_buy_again(self):
        with stars_environment(with_subscription(telegram_user(), now() - DAY)) as env:
            response, _ = await create_invoice(env)
        assert response.value.ok is True

    @pytest.mark.asyncio
    async def test_a_bot_api_failure_is_a_502_that_says_nothing_of_the_request(self):
        with stars_environment(telegram_user()) as env:
            response, client = await create_invoice(env, client=invoice_client(error=TelegramDeliveryError("status=500")))
        (error,) = response.errors
        assert error.status == 502
        assert error.message == "Telegram is unavailable, try again"
        assert BOT_TOKEN not in str(error)
        assert not error.data
        client.return_value.close.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_nothing_is_created_while_the_bot_token_is_not_configured(self):
        with stars_environment(telegram_user()) as env:
            response, client = await create_invoice(env, token="")
        assert response.errors[0].status == 503
        client.assert_not_called()


def bot_client(status: int = 200, body: dict | None = None, error: Exception | None = None):
    requests = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        if error:
            raise error
        return httpx.Response(status, json=body if body is not None else {"ok": True, "result": LINK})

    client = TelegramCustomerBotClient(bot_token=BOT_TOKEN)
    client._http_client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    return client, requests


INVOICE = dict(
    title="T", description="D", payload=f"dv1:{STARS_PRODUCT.id}:" + "a" * 32, price_stars=STARS_PRICE, price_label="T",
)


class TestCreateInvoiceLinkCall:

    @pytest.mark.asyncio
    async def test_the_bot_api_request(self):
        client, requests = bot_client()
        assert await client.create_invoice_link(**INVOICE) == LINK
        (request,) = requests
        assert str(request.url) == f"https://api.telegram.org/bot{BOT_TOKEN}/createInvoiceLink"
        assert json.loads(request.content) == {
            "title": "T", "description": "D", "payload": INVOICE["payload"],
            "provider_token": "", "currency": "XTR", "prices": [{"label": "T", "amount": STARS_PRICE}],
        }

    @pytest.mark.asyncio
    @pytest.mark.parametrize("status,body", [
        (400, {"ok": False, "description": "Bad Request: CURRENCY_INVALID"}),
        (401, {"ok": False, "description": "Unauthorized"}),
        (200, {"ok": False}),
        (200, {"ok": True, "result": ""}),
        (502, None),
    ])
    async def test_a_refusal_raises_without_the_token(self, status, body, caplog):
        client, _ = bot_client(status=status, body=body)
        with caplog.at_level("DEBUG"), pytest.raises(TelegramDeliveryError) as raised:
            await client.create_invoice_link(**INVOICE)
        assert BOT_TOKEN not in str(raised.value)
        assert BOT_TOKEN not in caplog.text

    @pytest.mark.asyncio
    async def test_a_network_error_raises_without_the_token(self, caplog):
        client, _ = bot_client(error=httpx.ConnectError(f"cannot reach /bot{BOT_TOKEN}/createInvoiceLink"))
        with caplog.at_level("DEBUG"), pytest.raises(TelegramDeliveryError) as raised:
            await client.create_invoice_link(**INVOICE)
        assert BOT_TOKEN not in str(raised.value)
        assert BOT_TOKEN not in caplog.text
        assert raised.value.__cause__ is None
        assert raised.value.__suppress_context__

    @pytest.mark.asyncio
    async def test_a_body_that_is_not_json_is_a_refusal(self):
        requests = []
        client = TelegramCustomerBotClient(bot_token=BOT_TOKEN)
        client._http_client = httpx.AsyncClient(
            transport=httpx.MockTransport(lambda request: httpx.Response(200, text="<html>"))
        )
        with pytest.raises(TelegramDeliveryError):
            await client.create_invoice_link(**INVOICE)


class TestInvoiceEndpoint:

    def test_it_takes_the_accounts_access_token_and_the_product(self, client):
        user_id = uuid4()
        token = BaseAuthUseCase.create_access_token(user_id, BaseAuthUseCase().user_granted_scopes)
        result = BaseUseCaseResponse(CreateStarsInvoiceResponse(ok=True, invoice_link=LINK))
        with patch.object(telegram_endpoints.CreateStarsInvoiceUseCase, "execute", new=AsyncMock(return_value=result)) as m:
            response = client.post("/v1/telegram/stars/invoice", json={"product_id": STARS_PRODUCT.id},
                                   headers={"Authorization": f"Bearer {token}"})
        assert response.status_code == 200
        assert response.json()["data"] == {"ok": True, "reason": None, "message": None, "invoice_link": LINK}
        request = m.await_args.args[0]
        assert (request.token.user_id, request.product_id) == (user_id, STARS_PRODUCT.id)

    def test_it_needs_a_login_and_the_write_scope(self, client):
        import jwt
        from time import time
        assert client.post("/v1/telegram/stars/invoice", json={"product_id": "x"}).status_code == 401
        read_only = jwt.encode(
            {"user_id": str(uuid4()), "scopes": ["profile.read"], "exp": time() + 60}, Settings.JWT_SECRET, "HS256"
        )
        response = client.post("/v1/telegram/stars/invoice", json={"product_id": "x"},
                               headers={"Authorization": f"Bearer {read_only}"})
        assert response.status_code == 403

    def test_the_price_list_is_read_with_the_accounts_access_token(self, client):
        from usecases.api.subscription.telegram_stars.models import ListStarsProductsResponse, StarsProduct
        result = BaseUseCaseResponse(ListStarsProductsResponse([
            StarsProduct(product_id=STARS_PRODUCT.id, access_level="basic", period_days=30, price_stars=STARS_PRICE),
        ]))
        assert client.get("/v1/telegram/stars/products").status_code == 401
        user_id = uuid4()
        token = BaseAuthUseCase.create_access_token(user_id, BaseAuthUseCase().user_granted_scopes)
        execute = AsyncMock(return_value=result)
        with patch.object(telegram_endpoints.ListStarsProductsUseCase, "execute", new=execute):
            response = client.get("/v1/telegram/stars/products", headers={"Authorization": f"Bearer {token}"})
        assert response.status_code == 200
        assert response.json()["data"] == [{
            "product_id": STARS_PRODUCT.id, "access_level": "basic", "period_days": 30, "price_stars": STARS_PRICE,
            "offer_price_stars": None, "currency": "XTR",
        }]
        assert execute.call_args.args[0].user_id == user_id

    def test_the_mini_app_routes_are_the_price_list_and_the_invoice(self):
        assert sorted(r.path for r in telegram_endpoints.mini_app_router_v1.routes) == [
            "/v1/telegram/stars/invoice", "/v1/telegram/stars/products",
        ]


class TestSignupSource:

    @pytest.mark.parametrize("tag", ["tg_channel_42", "a", "A-b_9", "x" * 64])
    def test_a_start_parameter_is_kept(self, tag):
        assert valid_signup_source(tag) == tag

    @pytest.mark.parametrize("tag", [None, "", "x" * 65, "has space", "ünï", "a.b", "a/b", "a&b=c", "<script>"])
    def test_anything_else_is_dropped(self, tag):
        assert valid_signup_source(tag) is None

    @pytest.mark.asyncio
    async def test_the_bot_names_the_source_of_a_new_account(self):
        storage = FakeUserStorage()
        with telegram_environment(storage):
            response = await EnsureTelegramAccountUseCase().execute(
                EnsureTelegramAccountRequest(telegram_id=TELEGRAM_ID, signup_source="channel_news_17")
            )
        assert storage.created[0].signup_source == "channel_news_17"
        assert response.value.signup_source == "channel_news_17"

    @pytest.mark.asyncio
    async def test_a_malformed_source_is_ignored_and_the_account_is_still_created(self):
        storage = FakeUserStorage()
        with telegram_environment(storage):
            response = await EnsureTelegramAccountUseCase().execute(
                EnsureTelegramAccountRequest(telegram_id=TELEGRAM_ID, signup_source="not a tag!" * 20)
            )
        assert not response.errors
        assert storage.created[0].signup_source is None
        assert response.value.signup_source is None

    @pytest.mark.asyncio
    async def test_the_first_source_is_never_replaced(self):
        existing = telegram_account()
        existing.signup_source = "first"
        storage = FakeUserStorage(existing=existing)
        with telegram_environment(storage):
            response = await EnsureTelegramAccountUseCase().execute(
                EnsureTelegramAccountRequest(telegram_id=TELEGRAM_ID, language_code="en", signup_source="second")
            )
        assert storage.updates == []
        assert response.value.signup_source == "first"

    @pytest.mark.asyncio
    async def test_an_account_without_a_source_takes_the_first_one_it_is_seen_with(self):
        store = FakeAccountStore(telegram_account())
        with telegram_environment(store):
            response = await EnsureTelegramAccountUseCase().execute(
                EnsureTelegramAccountRequest(telegram_id=TELEGRAM_ID, language_code="en", signup_source="later")
            )
        assert store.user.signup_source == "later"
        assert response.value.signup_source == "later"

    @pytest.mark.asyncio
    async def test_the_write_matches_only_a_document_that_still_has_no_source(self):
        """Write-once in the database too: a parallel request cannot replace what another just stored."""
        read_before = telegram_account()
        store = FakeAccountStore(read_before)
        store.doc["signup_source"] = "stored-meanwhile"
        with patch("usecases.storage.shortcuts.get_user_storage", return_value=store):
            await EnsureTelegramAccountUseCase.remember_source(read_before, "tag")
        assert store.user.signup_source == "stored-meanwhile"

    @pytest.mark.asyncio
    async def test_login_takes_the_source_from_the_signed_init_data(self):
        storage = FakeUserStorage()
        with telegram_environment(storage):
            response = await TelegramLoginUseCase().execute(
                TelegramLoginRequest(init_data=make_init_data(start_param="post_2026_10"))
            )
        assert not response.errors, response.errors
        assert storage.created[0].signup_source == "post_2026_10"

    @pytest.mark.asyncio
    async def test_login_without_a_start_parameter_leaves_the_source_empty(self):
        storage = FakeUserStorage()
        with telegram_environment(storage):
            await TelegramLoginUseCase().execute(TelegramLoginRequest(init_data=make_init_data()))
        assert storage.created[0].signup_source is None

    def test_a_start_parameter_changed_after_signing_fails_validation(self):
        forged = make_init_data(start_param="honest").replace("honest", "forged")
        with pytest.raises(TelegramInitDataError, match="signature"):
            read_init_data(forged, BOT_TOKEN, 3600)

    def test_a_start_parameter_added_after_signing_fails_validation(self):
        with pytest.raises(TelegramInitDataError, match="signature"):
            read_init_data(make_init_data() + "&start_param=forged", BOT_TOKEN, 3600)

    def test_the_login_request_has_no_unsigned_field_for_the_source(self):
        assert "signup_source" not in TelegramLoginRequest.model_fields
        assert "start_param" not in TelegramLoginRequest.model_fields

    def test_the_source_is_for_the_bot_not_shown_to_the_user(self):
        assert "signup_source" not in TelegramLoginResponse.model_fields
        assert "signup_source" not in GetProfileResponse.model_fields
