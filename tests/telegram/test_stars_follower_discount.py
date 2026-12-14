"""
A partner follower's first purchase for Stars: while the account holds the discount (and the catalogue turns it on
for Stars), the price list shows the discounted price and the invoice is one period at it, paid once and never
renewed. Precheck takes it only while the account still holds the discount; Adapty records the price paid, so the
partner's share is of what was paid.
"""
from decimal import ROUND_HALF_UP, Decimal
from uuid import uuid4

import pytest
from duality_config.catalog import discounted_stars

from model.payments.telegram_stars import StarsPaymentStatus
from tests.fakes.catalog import STARS_PRODUCT
from tests.telegram.bot_fakes import create_invoice
from tests.telegram.telegram_fakes import STARS_PRICE, TELEGRAM_ID, stars_environment, telegram_user
from usecases.api.subscription.telegram_stars.models import (GrantStarsPaymentRequest, ListStarsProductsRequest,
                                                             PrecheckStarsPaymentRequest)
from usecases.api.subscription.telegram_stars.payload import InvoicePayload
from usecases.api.subscription.telegram_stars.grant import GrantStarsPaymentUseCase
from usecases.api.subscription.telegram_stars.purchase import (CreateStarsInvoiceUseCase, ListStarsProductsUseCase,
                                                               PrecheckStarsPaymentUseCase)
from usecases.api.subscription.telegram_stars.registration import charge_price_usd

PERCENT = 50
OFFER_PRICE = discounted_stars(STARS_PRICE, PERCENT)


def half_price_usd() -> float:
    return float((Decimal(str(STARS_PRODUCT.price_usd)) / 2).quantize(Decimal("0.01"), ROUND_HALF_UP))


async def precheck(payload: str, amount: int):
    return (await PrecheckStarsPaymentUseCase().execute(PrecheckStarsPaymentRequest(
        telegram_id=TELEGRAM_ID, invoice_payload=payload, total_amount=amount))).value


async def grant(payload: str, amount: int, charge: str = "c1"):
    return await GrantStarsPaymentUseCase().execute(GrantStarsPaymentRequest(
        telegram_id=TELEGRAM_ID, invoice_payload=payload, total_amount=amount, telegram_payment_charge_id=charge))


async def price_list(user_id):
    return (await ListStarsProductsUseCase().execute(ListStarsProductsRequest(user_id=user_id))).value.root


class TestPayload:

    def test_a_discounted_payload_is_what_is_parsed(self):
        payload = InvoicePayload.discounted(STARS_PRODUCT.id, uuid4(), 66)
        assert str(payload).startswith("dv3:") and str(payload).endswith(":66")
        assert InvoicePayload.parse(str(payload)) == payload
        assert len(str(payload).encode()) <= 128

    @pytest.mark.parametrize("percent", ["0", "100", "05", "x", ""])
    def test_a_percent_outside_1_to_99_is_no_payload(self, percent):
        text = f"dv3:{STARS_PRODUCT.id}:{uuid4().hex}:{'a' * 16}:{percent}"
        assert InvoicePayload.parse(text) is None

    def test_the_prices_of_a_payload(self):
        full = InvoicePayload.new(STARS_PRODUCT.id, uuid4())
        discounted = InvoicePayload.discounted(STARS_PRODUCT.id, uuid4(), PERCENT)
        assert (full.price_stars(STARS_PRICE), full.price_usd(1.99)) == (STARS_PRICE, 1.99)
        assert (discounted.price_stars(225), discounted.price_usd(1.99)) == (113, 1.0)


@pytest.mark.asyncio
class TestPriceList:

    async def test_an_account_without_the_discount_sees_the_full_price_only(self):
        with stars_environment(telegram_user()) as env:
            (product,) = await price_list(env.user.uuid)

        assert (product.price_stars, product.offer_price_stars) == (STARS_PRICE, None)

    async def test_a_follower_sees_the_discounted_price_of_the_first_purchase(self):
        with stars_environment(telegram_user()) as env:
            env.holds_follower_discount(PERCENT)
            (product,) = await price_list(env.user.uuid)

        assert (product.price_stars, product.offer_price_stars) == (STARS_PRICE, OFFER_PRICE)

    async def test_a_discount_not_set_up_for_stars_shows_nothing(self):
        with stars_environment(telegram_user()) as env:
            env.holds_follower_discount(PERCENT, telegram_stars=False)
            (product,) = await price_list(env.user.uuid)

        assert product.offer_price_stars is None


@pytest.mark.asyncio
class TestInvoice:

    async def test_a_follower_gets_a_one_off_invoice_at_the_discount(self):
        with stars_environment(telegram_user()) as env:
            env.holds_follower_discount(PERCENT)
            response, client = await create_invoice(env, STARS_PRODUCT.id)

        assert response.value.ok is True
        call = client.return_value.create_invoice_link.await_args.kwargs
        assert call["price_stars"] == OFFER_PRICE
        assert call["subscription_period"] is None, "paid once: the discount never renews"
        sold = InvoicePayload.parse(call["payload"])
        assert (sold.product_id, sold.user_id, sold.discount_percent) == (STARS_PRODUCT.id, env.user.uuid, PERCENT)
        assert f"{PERCENT}%" in call["description"] and "без продления" in call["description"]  # a Russian account

    async def test_a_discount_not_set_up_for_stars_gets_the_subscription(self):
        with stars_environment(telegram_user()) as env:
            env.holds_follower_discount(PERCENT, telegram_stars=False)
            _, client = await create_invoice(env, STARS_PRODUCT.id)

        call = client.return_value.create_invoice_link.await_args.kwargs
        assert (call["price_stars"], call["subscription_period"]) == (STARS_PRICE, 2592000)
        assert InvoicePayload.parse(call["payload"]).discount_percent is None



@pytest.mark.parametrize("language,words", [("ru", "со скидкой 50%"), ("es", "50 % de descuento"),
                                            ("pt", "50% de desconto")])
def test_the_discounted_description_is_in_the_users_language(language, words):
    with stars_environment(telegram_user()):
        product = CreateStarsInvoiceUseCase.find_product(STARS_PRODUCT.id)
        _, description = CreateStarsInvoiceUseCase.invoice_texts(product, language, PERCENT)
    assert words in description and len(description) <= CreateStarsInvoiceUseCase.MAX_DESCRIPTION


@pytest.mark.asyncio
class TestPayment:

    async def test_the_discounted_invoice_is_paid_once_and_adapty_records_the_price_paid(self):
        with stars_environment(telegram_user()) as env:
            env.holds_follower_discount(PERCENT)
            _, client = await create_invoice(env, STARS_PRODUCT.id)
            payload = client.return_value.create_invoice_link.await_args.kwargs["payload"]

            assert (await precheck(payload, OFFER_PRICE)).ok is True
            paid = await grant(payload, OFFER_PRICE)

            assert not paid.errors, paid.errors
            (call,) = env.adapty.calls
            assert call["price_value"] == half_price_usd()
            assert call["subscription"].renews is False
            (payment,) = env.payments.all()
            assert payment.status == StarsPaymentStatus.APPLIED and payment.renews is False
            assert charge_price_usd(payment, CreateStarsInvoiceUseCase.find_product(STARS_PRODUCT.id)) == \
                half_price_usd()

    async def test_the_full_price_for_a_discounted_invoice_is_refused(self):
        with stars_environment(telegram_user()) as env:
            env.holds_follower_discount(PERCENT)
            payload = str(InvoicePayload.discounted(STARS_PRODUCT.id, env.user.uuid, PERCENT))
            answer = await precheck(payload, STARS_PRICE)

        assert (answer.ok, answer.reason) == (False, "amount_mismatch")

    async def test_a_discounted_invoice_is_refused_once_the_account_no_longer_holds_the_discount(self):
        with stars_environment(telegram_user()) as env:
            env.holds_follower_discount(PERCENT)
            _, client = await create_invoice(env, STARS_PRODUCT.id)
            payload = client.return_value.create_invoice_link.await_args.kwargs["payload"]
            env.loses_follower_discount()
            answer = await precheck(payload, OFFER_PRICE)

        assert (answer.ok, answer.reason) == (False, "offer_ended")
        assert answer.message

    async def test_a_charge_paid_at_the_discount_is_granted_even_if_the_discount_ended_since(self):
        """Precheck decides before the charge; a charge Telegram took is granted at the price its invoice says."""
        with stars_environment(telegram_user()) as env:
            payload = str(InvoicePayload.discounted(STARS_PRODUCT.id, env.user.uuid, PERCENT))
            paid = await grant(payload, OFFER_PRICE)

            assert not paid.errors, paid.errors
            assert env.adapty.calls[0]["price_value"] == half_price_usd()

    async def test_a_full_price_charge_keeps_the_products_price_in_adapty(self):
        with stars_environment(telegram_user()) as env:
            paid = await grant(str(InvoicePayload.new(STARS_PRODUCT.id, env.user.uuid)), STARS_PRICE)

            assert not paid.errors, paid.errors
            assert env.adapty.calls[0]["price_value"] == STARS_PRODUCT.price_usd
