"""
Basic monthly sold as a Telegram Stars subscription, through the bot's webhook.

Every Stars payment reaches Adapty as one period of a subscription
(setTransaction with purchase_type "subscription"): the first payment is its own
original transaction, a renewal continues it, a cancellation in Telegram turns
renewal off, a refund is sent on the period's own transaction.
"""
from datetime import datetime, timedelta, timezone

import pytest


from tests.fakes.catalog import BASIC_YEAR, STARS_PRODUCT
from tests.telegram.telegram_fakes import (
    OWNER, STARS_PRICE, STARS_PRICES, TELEGRAM_ID, make_charge, payload, stored_charge, telegram_user,
    with_subscription,
)
from tests.telegram.bot_fakes import bot_environment, handle, message_update
from usecases.api.telegram_bot.webhook import HandleTelegramUpdateUseCase
from model.payments.telegram_stars import StarsPaymentStatus
from sdk.usecase import ApplicationError

# The end of the first paid period: a date ahead of the run, whole seconds as Telegram sends it.
# A fixed date here turned the suite red on the day it passed.
FIRST_ENDS = (datetime.now(timezone.utc) + timedelta(days=30)).replace(microsecond=0)
SECOND_ENDS = FIRST_ENDS + timedelta(days=30)


def stars_payment(charge: str, ends: datetime | None, first: bool = False, recurring: bool = True,
                  invoice: str | None = None) -> dict:
    """A successful_payment as Telegram sends it for a Stars subscription."""
    payment = {"currency": "XTR", "total_amount": STARS_PRICE, "invoice_payload": invoice or payload(STARS_PRODUCT.id),
               "telegram_payment_charge_id": charge, "provider_payment_charge_id": ""}
    if recurring:
        payment.update(is_recurring=True, subscription_expiration_date=int(ends.timestamp()))
    if first:
        payment["is_first_recurring"] = True
    return message_update(successful_payment=payment)


def subscription_update(state: str, invoice: str | None = None) -> dict:
    """Update.subscription (BotSubscriptionUpdated) as Telegram sends it."""
    return {"update_id": hash((state, invoice)) % 10 ** 9, "subscription": {
        "user": {"id": TELEGRAM_ID, "is_bot": False, "first_name": "T", "language_code": "ru"},
        "invoice_payload": invoice or payload(STARS_PRODUCT.id), "state": state,
    }}


def new_invoice() -> str:
    """The payload of a new invoice link: dv2, with its own subscription nonce."""
    from usecases.api.subscription.telegram_stars.payload import InvoicePayload
    return str(InvoicePayload.new(STARS_PRODUCT.id, OWNER))


class TestTheSubscription:

    @pytest.mark.asyncio
    async def test_the_first_payment_is_a_renewing_subscription_until_telegrams_date(self):
        with bot_environment(telegram_user()) as env:
            assert (await handle(stars_payment("stx-1", FIRST_ENDS, first=True))).value.handled == "payment_granted"
            (call,) = env.adapty.calls
            terms = call["subscription"]
            assert (call["store"], call["store_product_id"], call["store_transaction_id"]) == (
                "telegram_stars", STARS_PRODUCT.stores.custom_store, "stx-1")
            assert (terms.original_transaction_id, terms.expires_at, terms.renews) == ("stx-1", FIRST_ENDS, True)
            assert call["customer_user_id"] == OWNER
            assert (call["price_value"], call["price_currency"]) == (STARS_PRODUCT.price_usd, "USD")
            charge = stored_charge(env, "stx-1")
            assert (charge.adapty_purchase_type, charge.access_until, charge.renews) == ("subscription", FIRST_ENDS, True)
            assert terms.grace_period_expires_at is None, "Adapty takes a grace period only with a billing issue"

    @pytest.mark.asyncio
    async def test_the_payer_is_told_telegrams_period_end_not_the_renewal_grace(self):
        from adapters.notifications.telegram_messages import local_date
        with bot_environment(telegram_user()) as env:
            await handle(stars_payment("stx-1", FIRST_ENDS, first=True))
            text = env.bot.send_message.await_args.kwargs["text"]
        assert local_date(FIRST_ENDS, "ru") in text
        assert local_date(FIRST_ENDS + timedelta(hours=24), "ru") not in text

    @pytest.mark.asyncio
    async def test_a_renewal_continues_the_same_original_transaction(self):
        with bot_environment(telegram_user()) as env:
            await handle(stars_payment("stx-1", FIRST_ENDS, first=True))
            first = stored_charge(env, "stx-1")
            response = await handle(stars_payment("stx-2", SECOND_ENDS))
            assert response.value.handled == "payment_granted"
            renewal = env.adapty.calls[1]
            terms = renewal["subscription"]
            assert renewal["store_transaction_id"] == "stx-2"
            assert terms.original_transaction_id == "stx-1", "same original transaction across renewals"
            assert terms.originally_purchased_at == first.created_at.replace(tzinfo=timezone.utc)
            assert terms.expires_at == SECOND_ENDS
            assert terms.renews is True
            assert stored_charge(env, "stx-2").original_charge_id == "stx-1"

    @pytest.mark.asyncio
    async def test_a_renewal_is_registered_while_the_subscription_it_renews_is_active(self):
        """Telegram charges a renewal without a pre-checkout query: nothing refuses it as already subscribed."""
        with bot_environment(with_subscription(telegram_user(), FIRST_ENDS)) as env:
            await handle(stars_payment("stx-1", FIRST_ENDS, first=True))
            await handle(stars_payment("stx-2", SECOND_ENDS))
            assert [c["store_transaction_id"] for c in env.adapty.calls] == ["stx-1", "stx-2"]
            assert stored_charge(env, "stx-2").status == StarsPaymentStatus.APPLIED

    @pytest.mark.asyncio
    async def test_a_payment_without_subscription_fields_is_one_period_that_does_not_renew(self):
        with bot_environment(telegram_user()) as env:
            await handle(stars_payment("stx-plain", None, recurring=False))
            terms = env.adapty.calls[0]["subscription"]
            charge = stored_charge(env, "stx-plain")
            assert terms.renews is False
            assert terms.original_transaction_id == "stx-plain"
            assert terms.expires_at == charge.created_at.replace(tzinfo=timezone.utc) + timedelta(days=30)


class TestRenewalChangesInTelegram:

    @pytest.mark.asyncio
    @pytest.mark.parametrize("state,renews,billing", [("canceled", False, False), ("active", True, False),
                                                       ("failed", False, True)])
    async def test_the_current_period_is_sent_again_with_its_renewal_status(self, state, renews, billing):
        with bot_environment(telegram_user()) as env:
            await handle(stars_payment("stx-1", FIRST_ENDS, first=True))
            await handle(stars_payment("stx-2", SECOND_ENDS))
            response = await handle(subscription_update(state))
            assert response.value.handled == f"subscription_{state}"
            update = env.adapty.calls[-1]
            terms = update["subscription"]
            assert update["store_transaction_id"] == "stx-2", "the period's own id: an update, not a renewal"
            assert (terms.original_transaction_id, terms.expires_at, terms.renews) == ("stx-1", SECOND_ENDS, renews)
            assert terms.renew_status_changed_at is not None
            assert (terms.billing_issue_detected_at is not None) is billing
            assert (terms.grace_period_expires_at is not None) is billing
            assert stored_charge(env, "stx-2").renews is renews

    @pytest.mark.asyncio
    async def test_a_change_for_a_subscription_not_on_file_changes_nothing(self):
        with bot_environment(telegram_user()) as env:
            assert (await handle(subscription_update("canceled"))).value.handled == "subscription_unknown"
            assert env.adapty.calls == []

    @pytest.mark.asyncio
    async def test_adapty_down_makes_telegram_deliver_it_again(self):
        with bot_environment(telegram_user()) as env:
            await handle(stars_payment("stx-1", FIRST_ENDS, first=True))
            env.adapty.fail = ApplicationError(status=503, message="down", error_source="adapty")
            response = await handle(subscription_update("canceled"))
            assert response.errors
            assert response.errors[0].status == 503


class TestRefunds:

    @pytest.mark.asyncio
    async def test_a_refund_of_a_renewal_is_sent_on_that_period_of_the_same_subscription(self):
        with bot_environment(telegram_user()) as env:
            await handle(stars_payment("stx-1", FIRST_ENDS, first=True))
            await handle(stars_payment("stx-2", SECOND_ENDS))
            response = await handle(message_update(refunded_payment={
                "currency": "XTR", "total_amount": STARS_PRICE, "invoice_payload": payload(STARS_PRODUCT.id),
                "telegram_payment_charge_id": "stx-2",
            }))
            assert response.value.handled == "refund_recorded"
            (refund,) = [c for c in env.adapty.calls if c.get("refunded_at")]
            terms = refund["subscription"]
            assert refund["store_transaction_id"] == "stx-2"
            assert refund["cancellation_reason"] == "refund"
            assert (terms.original_transaction_id, terms.expires_at, terms.renews) == ("stx-1", SECOND_ENDS, False)
            assert stored_charge(env, "stx-2").status == StarsPaymentStatus.REFUNDED
            # and the subscription is not charged again
            env.telegram.return_value.edit_user_star_subscription.assert_awaited_once_with(
                TELEGRAM_ID, "stx-1", is_canceled=True)
            last = env.adapty.calls[-1]
            assert (last["store_transaction_id"], last["subscription"].renews) == ("stx-1", False)
            assert stored_charge(env, "stx-1").renews is False

    @pytest.mark.asyncio
    async def test_a_charge_registered_as_a_one_time_purchase_is_refunded_as_one(self):
        with bot_environment(telegram_user()) as env:
            env.payments.docs["old"] = make_charge(
                "old", product_id=BASIC_YEAR.id, invoice_payload=payload(BASIC_YEAR.id),
                amount_stars=STARS_PRICES[BASIC_YEAR.id],
            ).serialize()
            response = await handle(message_update(refunded_payment={
                "currency": "XTR", "total_amount": STARS_PRICES[BASIC_YEAR.id],
                "invoice_payload": payload(BASIC_YEAR.id),
                "telegram_payment_charge_id": "old",
            }))
            assert response.value.handled == "refund_recorded"
            refund = env.adapty.calls[-1]
            assert refund.get("subscription") is None
            assert refund["store_product_id"] == BASIC_YEAR.stores.custom_store


class TestAReturningSubscriber:
    """Subscribe, cancel, let it lapse, subscribe again, renew: the renewal belongs to the second subscription."""

    @pytest.mark.asyncio
    async def test_renewals_of_a_new_subscription_attach_to_it_not_to_the_old_one(self):
        old, new = new_invoice(), new_invoice()
        assert old != new and all(len(p.encode()) <= 128 for p in (old, new))
        with bot_environment(telegram_user()) as env:
            await handle(stars_payment("stx-a1", FIRST_ENDS, first=True, invoice=old))
            await handle(stars_payment("stx-a2", SECOND_ENDS, invoice=old))
            assert (await handle(subscription_update("canceled", old))).value.handled == "subscription_canceled"
            # ... it lapses; months later the user subscribes again
            later = SECOND_ENDS + timedelta(days=90)
            await handle(stars_payment("stx-b1", later, first=True, invoice=new))
            await handle(stars_payment("stx-b2", later + timedelta(days=30), invoice=new))
            renewal = env.adapty.calls[-1]
            assert renewal["store_transaction_id"] == "stx-b2"
            assert renewal["subscription"].original_transaction_id == "stx-b1"
            assert stored_charge(env, "stx-b2").original_charge_id == "stx-b1"
            assert stored_charge(env, "stx-a2").original_charge_id == "stx-a1"
            # a cancellation now names the new subscription only
            await handle(subscription_update("canceled", new))
            update = env.adapty.calls[-1]
            assert (update["store_transaction_id"], update["subscription"].renews) == ("stx-b2", False)
            assert stored_charge(env, "stx-a2").renews is False
            assert stored_charge(env, "stx-b1").renews is True

    def test_old_dv1_payloads_are_still_read(self):
        from usecases.api.subscription.telegram_stars.payload import InvoicePayload
        old = InvoicePayload.parse(payload(STARS_PRODUCT.id))
        assert (old.product_id, old.user_id, old.nonce) == (STARS_PRODUCT.id, OWNER, None)
        assert str(old).startswith("dv1:")


class TestStoppingTheRenewalFromOurSide:
    """editUserStarSubscription(is_canceled) in Telegram, renew_status false in Adapty, renews false on file."""

    @pytest.mark.asyncio
    async def test_deleting_the_account_stops_its_stars_renewal(self):
        from usecases.api.subscription.telegram_stars.renewal import stop_renewals_of
        invoice = new_invoice()
        with bot_environment(telegram_user()) as env:
            await handle(stars_payment("stx-1", FIRST_ENDS, first=True, invoice=invoice))
            await handle(stars_payment("stx-2", SECOND_ENDS, invoice=invoice))
            await stop_renewals_of(OWNER, TELEGRAM_ID, reason="account_deleted")
            env.telegram.return_value.edit_user_star_subscription.assert_awaited_once_with(
                TELEGRAM_ID, "stx-1", is_canceled=True)
            last = env.adapty.calls[-1]
            assert (last["store_transaction_id"], last["subscription"].renews) == ("stx-2", False)
            assert last["subscription"].grace_period_expires_at is None
            assert stored_charge(env, "stx-2").renews is False

    @pytest.mark.asyncio
    async def test_the_deactivation_use_case_calls_it(self):
        from unittest.mock import AsyncMock, MagicMock, patch
        from usecases.api.profile.edit.deactivate import usecase as module
        user = telegram_user()
        uc = module.DeactivateAccountUseCase()
        uc.find_user = AsyncMock(return_value=user)
        with patch.object(module, "SendEmailEvent", MagicMock(raise_background=AsyncMock())), \
                patch.object(module, "MessageFactory") as messages, \
                patch.object(module, "BanUserUseCase") as ban, \
                patch.object(uc, "find_sessions", new=AsyncMock(return_value=[])), \
                patch("usecases.api.subscription.telegram_stars.renewal.stop_renewals_of", new=AsyncMock()) as stop:
            messages.return_value.account_deactivated = AsyncMock(return_value=MagicMock())
            ban.return_value.execute = AsyncMock()
            from sdk.security.model import Token
            from usecases.api.profile.edit.deactivate.request import DeactivateAccountRequest
            await uc.execute(DeactivateAccountRequest(token=Token(exp=0, jwt_string="x", scopes=[], user_id=OWNER)))
        stop.assert_awaited_once_with(OWNER, TELEGRAM_ID, reason="account_deleted")

    @pytest.mark.asyncio
    async def test_a_renewal_for_nobody_is_rejected_and_its_renewal_stopped(self):
        from usecases.api.subscription.telegram_stars.grant import GrantStarsPaymentUseCase
        invoice = new_invoice()
        with bot_environment(telegram_user()) as env:
            await handle(stars_payment("stx-1", FIRST_ENDS, first=True, invoice=invoice))
            env.accounts.doc = None                    # the account was deleted since
            from unittest.mock import AsyncMock, patch
            with patch("usecases.api.auth.telegram_auth.base.BaseTelegramAuthUseCase.find_deactivated_account",
                       new=AsyncMock(return_value=telegram_user())), \
                    patch.object(HandleTelegramUpdateUseCase, "ensure_account", new=AsyncMock()):
                await handle(stars_payment("stx-2", SECOND_ENDS, invoice=invoice))
                counts = await GrantStarsPaymentUseCase.settle_pending(
                    timedelta(0), now=datetime.now(timezone.utc) + timedelta(minutes=5))
            assert counts == {"rejected": 1}
            assert stored_charge(env, "stx-2").reject_reason == "no_account"
            env.telegram.return_value.edit_user_star_subscription.assert_awaited_once_with(
                TELEGRAM_ID, "stx-1", is_canceled=True)

    @pytest.mark.asyncio
    async def test_a_telegram_failure_is_alerted_and_adapty_is_still_told(self, caplog):
        import logging
        from adapters.telegram.customer_bot import TelegramDeliveryError
        from usecases.api.subscription.telegram_stars.renewal import stop_renewal
        invoice = new_invoice()
        with bot_environment(telegram_user()) as env, caplog.at_level(logging.ERROR):
            await handle(stars_payment("stx-1", FIRST_ENDS, first=True, invoice=invoice))
            env.telegram.return_value.edit_user_star_subscription.side_effect = TelegramDeliveryError("status=400")
            await stop_renewal(TELEGRAM_ID, invoice, reason="void")
            assert env.adapty.calls[-1]["subscription"].renews is False
        assert any("STARS_RENEWAL_NOT_STOPPED" in r.getMessage() for r in caplog.records)


class TestWhichChargeIdTelegramWants:
    """editUserStarSubscription: the subscription's first payment first, then the latest one."""

    @pytest.mark.asyncio
    async def test_the_latest_charge_is_tried_when_the_first_is_refused(self, caplog):
        import logging
        from adapters.telegram.customer_bot import TelegramDeliveryError
        from usecases.api.subscription.telegram_stars.renewal import stop_renewal
        invoice = new_invoice()
        with bot_environment(telegram_user()) as env, caplog.at_level(logging.WARNING):
            await handle(stars_payment("stx-1", FIRST_ENDS, first=True, invoice=invoice))
            await handle(stars_payment("stx-2", SECOND_ENDS, invoice=invoice))
            edit = env.telegram.return_value.edit_user_star_subscription
            edit.side_effect = [TelegramDeliveryError("status=400"), None]
            await stop_renewal(TELEGRAM_ID, invoice, reason="void")
            assert [c.args[1] for c in edit.await_args_list] == ["stx-1", "stx-2"]
        assert not any("STARS_RENEWAL_NOT_STOPPED" in r.getMessage() for r in caplog.records)

    @pytest.mark.asyncio
    async def test_the_first_charge_is_enough_when_telegram_accepts_it(self, caplog):
        import logging
        from usecases.api.subscription.telegram_stars.renewal import stop_renewal
        invoice = new_invoice()
        with bot_environment(telegram_user()) as env, caplog.at_level(logging.WARNING):
            await handle(stars_payment("stx-1", FIRST_ENDS, first=True, invoice=invoice))
            await handle(stars_payment("stx-2", SECOND_ENDS, invoice=invoice))
            await stop_renewal(TELEGRAM_ID, invoice, reason="void")
            env.telegram.return_value.edit_user_star_subscription.assert_awaited_once_with(
                TELEGRAM_ID, "stx-1", is_canceled=True)


class TestARenewingSubscriberIsRecognised:
    """The tier of a renewing period ends a grace period after it: it is still the Stars subscription."""

    @pytest.mark.asyncio
    async def test_after_adaptys_subscription_started_the_plan_and_precheck_see_a_stars_subscription(self):
        from unittest.mock import patch
        from adapters.adapty.event import AdaptyEventType
        from tests.adapty_v2.adapty_fakes import build_request, stub_package_handler
        from model.account.account import ProfileTier
        from usecases.api.subscription.adapty_purchase import RENEWAL_GRACE
        from usecases.api.subscription.adapty_v2.events.subscription_events import SubscriptionEventProcessor
        from usecases.api.subscription.telegram_stars.models import PrecheckStarsPaymentRequest
        from usecases.api.subscription.telegram_stars.purchase import PrecheckStarsPaymentUseCase
        from usecases.api.vpn.subscription.info import BaseSubscriptionInfoUseCase
        ends = (datetime.now(timezone.utc) + timedelta(days=30)).replace(microsecond=0)
        invoice = new_invoice()
        with bot_environment(telegram_user()) as env:
            await handle(stars_payment("stx-1", ends, first=True, invoice=invoice))
            processor = SubscriptionEventProcessor()
            with patch.object(processor, "_get_package_handler", return_value=stub_package_handler()):
                await processor.process(build_request(
                    AdaptyEventType.SUBSCRIPTION_STARTED, OWNER, store="telegram_stars",
                    vendor_product_id=STARS_PRODUCT.stores.custom_store, access_level_id=STARS_PRODUCT.access_level,
                    environment="Production",
                    subscription_expires_at=ends, will_renew=True, is_active=True, transaction_id="stx-1",
                ))
            user = env.user
            assert user.tier.tier == ProfileTier.SUBSCRIPTION
            assert user.tier.active_until == ends + RENEWAL_GRACE

            plan = await BaseSubscriptionInfoUseCase.plan(user)
            assert (plan.source, plan.will_renew) == ("telegram_stars", True)

            answer = (await PrecheckStarsPaymentUseCase().execute(PrecheckStarsPaymentRequest(
                telegram_id=TELEGRAM_ID, invoice_payload=new_invoice(), total_amount=STARS_PRICE,
            ))).value
            assert (answer.ok, answer.reason) == (False, "stars_subscribed")
