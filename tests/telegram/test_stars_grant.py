"""
Telegram Stars: catalogue, pre-checkout answer, and the grant, which registers the
charge in Adapty (custom store ``telegram_stars``) like a payment with a payment method.
"""
import asyncio
import logging
from datetime import timedelta
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

import pytest
from pymongo.errors import DuplicateKeyError


from tests.redis_server import needs_redis, redis_url  # noqa: F401
from tests.fakes.catalog import (BASIC_YEAR, PAYMENT_METHOD_STORE, PREMIUM_MONTH, PREMIUM_YEAR, SMALL_PACKAGE, STARS_PRODUCT)
from tests.telegram.telegram_fakes import (
    DAY, OWNER, STARS, make_charge, STARS_PRICE, STARS_PRICES, STARS_PRICES_AS_SOLD, TELEGRAM_ID, grant_charge, now,
    payload, stars_catalog,
    stars_environment, stored_charge, telegram_user, with_subscription,
)
from adapters.notifications.telegram_messages import TelegramNotice, local_date, notice_text
from model.account.account import ProfileTier
from duality_config.catalog import InstalledConfig, Store
from model.payments.telegram_stars import StarsPaymentStatus
from model.payment.product_package import ProductPackage
from model.traffic.package import PackageID
from sdk.lock import LockAcquiringError
from sdk.usecase import ApplicationError
from usecases.api.auth.telegram_auth.base import BaseTelegramAuthUseCase
from usecases.api.subscription.adapty_purchase import adapty_transaction_id
from usecases.api.subscription.telegram_stars.grant import GrantStarsPaymentUseCase
from tests.adapty_v2.adapty_fakes import AccessLevel
from usecases.api.subscription.telegram_stars.models import (
    GrantStarsPaymentRequest, ListStarsProductsRequest, PrecheckStarsPaymentRequest,
)
from usecases.api.subscription.telegram_stars.purchase import (
    ListStarsProductsUseCase, PrecheckStarsPaymentUseCase,
)

ADAPTY_DOWN = ApplicationError(status=503, message="Adapty service unavailable", error_source="adapty")


class TestCatalogue:

    def test_the_three_subscriptions_are_sold_for_stars_at_the_config_prices(self):
        sold = {p.config_product_id: p for p in stars_catalog().get_telegram_stars_products()}
        assert {k: v.telegram_stars_price for k, v in sold.items()} == STARS_PRICES
        assert sold[STARS_PRODUCT.id].access_level == STARS_PRODUCT.access_level
        assert sold[PREMIUM_YEAR.id].access_level == AccessLevel.PREMIUM
        assert ProductPackage.of(sold[PREMIUM_YEAR.id]) == PackageID.RECURRENT_LARGE
        assert (sold[STARS_PRODUCT.id].period_months, sold[BASIC_YEAR.id].period_months) == (
            STARS_PRODUCT.period_months, BASIC_YEAR.period_months)

    def test_adapty_reports_a_stars_purchase_under_the_custom_store_product_id(self):
        catalog = stars_catalog()
        for store_id, config_id in ((STARS_PRODUCT.stores.custom_store, STARS_PRODUCT.id),
                                    (BASIC_YEAR.stores.custom_store, BASIC_YEAR.id),
                                    (PREMIUM_YEAR.stores.custom_store, PREMIUM_YEAR.id)):
            product = catalog.resolve_product(store_id, Store.TELEGRAM_STARS.value)
            assert product.config_product_id == config_id
            assert product.custom_store_product_id == store_id
            assert catalog.get_telegram_stars_product(config_id) is product
            assert product.price_usd
            assert product.price_usd > 0

    @pytest.mark.parametrize("product_id", [PREMIUM_MONTH.id, SMALL_PACKAGE.id, STARS_PRODUCT.id, "nope"])
    def test_other_products_and_config_ids_are_not_adapty_stars_ids(self, product_id):
        assert stars_catalog().get_by_vendor_product_id(product_id, Store.TELEGRAM_STARS.value) is None

    def test_stars_ids_do_not_leak_into_the_other_stores(self):
        catalog = stars_catalog()
        for store in (Store.APP_STORE.value, Store.PLAY_STORE.value, Store.STRIPE.value, PAYMENT_METHOD_STORE,
                      Store.ADAPTY.value):
            assert catalog.get_by_vendor_product_id(STARS_PRODUCT.id, store) is None

    def test_a_config_release_without_stars_prices_sells_nothing(self):
        """The pinned duality-config (before 1.11.0) has no telegramStars block."""
        import duality_config
        pinned_has_stars = any("telegramStars" in p["stores"] for p in duality_config.products())
        assert bool(InstalledConfig.catalog().get_telegram_stars_products()) == pinned_has_stars

    @pytest.mark.asyncio
    @pytest.mark.parametrize("prices", [STARS_PRICES, STARS_PRICES_AS_SOLD], ids=["several", "as-sold"])
    async def test_the_price_list_is_the_one_monthly_subscription_with_either_config(self, prices):
        with stars_environment(telegram_user()), \
                patch.object(InstalledConfig, "catalog", return_value=stars_catalog(prices)):
            response = await ListStarsProductsUseCase().execute(ListStarsProductsRequest())
        listed = {p.product_id: (p.price_stars, p.period_days, p.access_level, p.currency) for p in response.value.root}
        assert listed == {
            STARS_PRODUCT.id: (STARS_PRICE, 30 * STARS_PRODUCT.period_months, STARS_PRODUCT.access_level, "XTR"),
        }

    @pytest.mark.asyncio
    async def test_without_any_stars_price_the_list_is_empty_and_an_invoice_is_refused(self):
        from tests.telegram.bot_fakes import create_invoice
        with stars_environment(telegram_user()) as env, \
                patch.object(InstalledConfig, "catalog", return_value=stars_catalog({})):
            response = await ListStarsProductsUseCase().execute(ListStarsProductsRequest())
            assert response.value.root == []
            invoice, client = await create_invoice(env, STARS_PRODUCT.id)
            assert invoice.value.reason == "unknown_product"
            client.return_value.create_invoice_link.assert_not_awaited()


class TestGrantRegistersThePurchaseInAdapty:

    @pytest.mark.asyncio
    async def test_the_transaction_is_a_subscription_period_of_the_stars_store(self):
        product_id, store_product_id, usd = STARS_PRODUCT.id, STARS_PRODUCT.stores.custom_store, STARS_PRODUCT.price_usd
        with stars_environment(telegram_user()) as env:
            response = await grant_charge(product_id, charge_id="tg-1")
            assert not response.errors, response.errors
            (call,) = env.adapty.calls
            assert call["store"] == "telegram_stars"
            assert call["store_product_id"] == store_product_id
            assert call["store_transaction_id"] == "tg-1"
            assert call["customer_user_id"] == OWNER
            assert (call["price_value"], call["price_currency"]) == (usd, "USD")
            assert call.get("refunded_at") is None
            terms = call["subscription"]
            charge = stored_charge(env, "tg-1")
            assert terms.original_transaction_id == "tg-1" and terms.renews is False, "a plain payment does not renew"
            assert terms.expires_at == terms.originally_purchased_at + timedelta(days=30)
            assert charge.status == StarsPaymentStatus.APPLIED
            assert charge.adapty_transaction_id == "tg-1"
            assert response.value.pending is False
            assert response.value.access_until is not None

    @pytest.mark.asyncio
    async def test_the_tier_is_not_written_here_but_by_adaptys_webhook(self):
        with stars_environment(telegram_user()) as env:
            await grant_charge()
            assert env.user.tier.tier == ProfileTier.FREE
            assert env.accounts.writes == 0

    @pytest.mark.asyncio
    async def test_the_adapty_profile_is_ensured_first_and_its_failure_does_not_stop_the_purchase(self):
        with stars_environment(telegram_user()) as env:
            await grant_charge()
            assert env.adapty.created_profiles == [str(OWNER)]
            env.adapty.fail_profile = ApplicationError(status=503, message="down", error_source="adapty")
            response = await grant_charge(charge_id="c2")
            assert response.value.pending is False
            assert len(env.adapty.calls) == 2

    @pytest.mark.asyncio
    async def test_a_charge_id_longer_than_adapty_allows_is_sent_hashed_the_same_way_every_time(self):
        long_id = "stx" + "A" * 120
        with stars_environment(telegram_user()) as env:
            await grant_charge(charge_id=long_id)
            sent = env.adapty.calls[0]["store_transaction_id"]
            assert len(sent) == 50
            assert sent == adapty_transaction_id(long_id) != long_id
            assert stored_charge(env, long_id).adapty_transaction_id == sent

    @pytest.mark.asyncio
    async def test_a_repeat_registers_nothing_again(self):
        with stars_environment(telegram_user()) as env:
            await grant_charge(charge_id="c1")
            again = await grant_charge(charge_id="c1")
            assert again.value.already_processed is True
            assert len(env.adapty.calls) == 1

    @pytest.mark.asyncio
    async def test_six_simultaneous_reports_make_one_record_and_one_transaction(self):
        with stars_environment(telegram_user()) as env:
            responses = await asyncio.gather(*[grant_charge(charge_id="same") for _ in range(6)])
            assert all(not r.errors for r in responses)
            assert len(env.payments.all()) == 1
            assert len(env.adapty.calls) == 1


class TestThePayerIsTold:

    @pytest.mark.asyncio
    async def test_without_an_active_access_level_in_adaptys_answer_the_notice_names_no_date(self):
        with stars_environment(telegram_user()) as env:
            env.adapty.report_access_level = False
            env.adapty.fail = ADAPTY_DOWN
            await grant_charge(charge_id="c1")
            env.adapty.fail = None
            await GrantStarsPaymentUseCase.settle_pending(timedelta(0), now=now() + timedelta(minutes=5))
            assert stored_charge(env, "c1").access_confirmed is False
            told = env.queued.await_args.args[0]
            assert "активируется" in told.text
            assert "до " not in told.text


class TestAdaptyRefusingTheTransaction:
    """A 4xx from Adapty is its setup (product, store), not a passing failure."""

    REFUSED = ApplicationError(status=400, message="unknown store product", error_source="adapty")

    @pytest.mark.asyncio
    async def test_the_charge_waits_alerted_once_and_the_sweep_leaves_it(self, caplog):
        with stars_environment(telegram_user()) as env, caplog.at_level(logging.ERROR):
            env.adapty.fail = self.REFUSED
            response = await grant_charge(charge_id="c1")
            assert not response.errors
            assert response.value.pending is True
            charge = stored_charge(env, "c1")
            assert charge.status == StarsPaymentStatus.PENDING
            assert charge.adapty_refused.startswith("400")
            for minutes in (5, 20, 40):
                assert await GrantStarsPaymentUseCase.settle_pending(
                    timedelta(0), now=now() + timedelta(minutes=minutes)) == {}
        markers = [r for r in caplog.records if "STARS_ADAPTY_REFUSED" in r.getMessage()]
        assert len(markers) == 1
        assert "c1" in markers[0].getMessage()

    GRACE_REFUSED = ApplicationError(
        status=400, error_source="adapty",
        message='Adapty API error: {"errors":[{"source":"data","errors":["If grace_period_expires_at is specified, '
                'billing_issue_detected_at must also be specified."]}],"error_code":"grace_period_billing_error"}',
    )

    @pytest.mark.asyncio
    async def test_a_charge_refused_for_the_grace_period_is_registered_by_the_next_sweep(self):
        with stars_environment(telegram_user()) as env:
            env.adapty.fail = self.GRACE_REFUSED
            await grant_charge(charge_id="c1")
            assert stored_charge(env, "c1").adapty_refused.startswith("400")
            env.adapty.fail = None
            counts = await GrantStarsPaymentUseCase.settle_pending(timedelta(0), now=now() + timedelta(minutes=5))
            charge = stored_charge(env, "c1")
        assert counts == {"applied": 1}
        assert charge.status == StarsPaymentStatus.APPLIED
        assert charge.adapty_refused is None
        assert env.adapty.calls[-1]["subscription"] is not None, "registered as a subscription period"
        assert env.adapty.calls[-1]["subscription"].grace_period_expires_at is None

    @pytest.mark.asyncio
    async def test_another_refusal_still_waits_for_a_person(self):
        with stars_environment(telegram_user()) as env:
            env.adapty.fail = self.REFUSED
            await grant_charge(charge_id="c1")
            env.adapty.fail = None
            counts = await GrantStarsPaymentUseCase.settle_pending(timedelta(0), now=now() + timedelta(minutes=5))
        assert counts == {}

    @pytest.mark.asyncio
    async def test_a_4xx_after_the_profile_could_not_be_ensured_is_retried_not_held(self):
        with stars_environment(telegram_user()) as env:
            env.adapty.fail_profile = ApplicationError(status=503, message="down", error_source="adapty")
            env.adapty.fail = ApplicationError(status=404, message="profile not found", error_source="adapty")
            response = await grant_charge(charge_id="c1")
            assert response.value.pending is True
            assert response.value.needs_review is False
            assert stored_charge(env, "c1").adapty_refused is None
            env.adapty.fail_profile = env.adapty.fail = None
            assert await GrantStarsPaymentUseCase.settle_pending(
                timedelta(0), now=now() + timedelta(minutes=5)) == {"applied": 1}

    @pytest.mark.asyncio
    async def test_the_payer_of_a_refused_charge_is_told_support_is_checking(self):
        from tests.telegram.bot_fakes import bot_environment, handle, payment_update, said
        with bot_environment(telegram_user()) as env:
            env.adapty.fail = self.REFUSED
            response = await handle(payment_update(payload(), charge="c1"))
            assert response.value.handled == "payment_checking"
            assert said(env)["text"] == notice_text(TelegramNotice.BOT_PAYMENT_CHECKING, "ru")

    @pytest.mark.asyncio
    @pytest.mark.parametrize("status", [429, 500, 503])
    async def test_throttling_and_server_errors_are_retried(self, status):
        with stars_environment(telegram_user()) as env:
            env.adapty.fail = ApplicationError(status=status, message="x", error_source="adapty")
            await grant_charge(charge_id="c1")
            assert stored_charge(env, "c1").adapty_refused is None
            env.adapty.fail = None
            assert await GrantStarsPaymentUseCase.settle_pending(
                timedelta(0), now=now() + timedelta(minutes=5)) == {"applied": 1}


class TestChargeWritesAreFieldOnly:

    @pytest.mark.asyncio
    async def test_the_alert_does_not_restore_a_stale_copy_of_the_charge(self):
        from usecases.api.subscription.telegram_stars import payments
        with stars_environment(telegram_user()) as env:
            env.adapty.fail = ADAPTY_DOWN
            await grant_charge(charge_id="c1")
            stale = stored_charge(env, "c1")
            env.payments.docs["c1"]["status"] = "APPLIED"            # registered meanwhile
            env.payments.docs["c1"]["adapty_transaction_id"] = "c1"
            await payments.mark_alerted(stale)
            stored = stored_charge(env, "c1")
            assert stored.pending_alerted is True
            assert stored.status == StarsPaymentStatus.APPLIED
            assert stored.adapty_transaction_id == "c1"

    @pytest.mark.asyncio
    async def test_attaching_the_account_writes_one_field(self):
        with stars_environment(None) as env:
            await grant_charge(charge_id="c1")
            env.accounts.doc = telegram_user().serialize()
            calls = []
            original = env.payments.update

            async def recording(item, spec, upsert=True, custom_update_set=None):
                calls.append(custom_update_set)
                return await original(item, spec, upsert, custom_update_set)

            env.payments.update = recording
            env.adapty.fail = ADAPTY_DOWN
            await GrantStarsPaymentUseCase().record(
                GrantStarsPaymentRequest(telegram_id=TELEGRAM_ID, invoice_payload=payload(),
                                         telegram_payment_charge_id="c1", total_amount=STARS_PRICE),
                env.user,
            )
            assert {"$set": {"user_id": str(OWNER)}} in calls


class TestAPaidChargeIsNeverLost:

    @pytest.mark.asyncio
    async def test_with_adapty_down_the_charge_stays_pending_and_the_sweep_registers_it_and_tells_the_user(self):
        with stars_environment(telegram_user()) as env:
            env.adapty.fail = ADAPTY_DOWN
            response = await grant_charge(charge_id="c1")
            assert not response.errors
            assert response.value.pending is True
            assert stored_charge(env, "c1").status == StarsPaymentStatus.PENDING

            env.adapty.fail = None
            counts = await GrantStarsPaymentUseCase.settle_pending(timedelta(minutes=2), now=now() + timedelta(minutes=3))
            assert counts == {"applied": 1}
            assert len(env.adapty.calls) == 1
            told = env.queued.await_args.args[0]
            assert told.chat_id == TELEGRAM_ID
            assert "Оплата получена" in told.text

    @pytest.mark.asyncio
    async def test_a_refusal_from_adapty_is_retried_by_the_sweep_not_rejected(self):
        with stars_environment(telegram_user()) as env:
            env.adapty.fail = ApplicationError(status=400, message="bad", error_source="adapty")
            response = await grant_charge(charge_id="c1")
            assert not response.errors
            assert response.value.pending is True
            assert stored_charge(env, "c1").status == StarsPaymentStatus.PENDING

    @pytest.mark.asyncio
    async def test_the_charge_is_recorded_even_when_its_lock_cannot_be_had(self):
        busy = MagicMock()
        busy.create_lock = MagicMock(side_effect=LockAcquiringError(message="busy"))
        with stars_environment(telegram_user()) as env, patch(f"{STARS}.registration.DMELock", busy):
            response = await grant_charge()
            assert not response.errors
            assert response.value.pending is True
            assert stored_charge(env, "c1").status == StarsPaymentStatus.PENDING

    @pytest.mark.asyncio
    async def test_the_sweep_leaves_a_fresh_charge_to_the_webhook(self):
        with stars_environment(telegram_user()) as env:
            env.adapty.fail = ADAPTY_DOWN
            await grant_charge()
            env.adapty.fail = None
            assert await GrantStarsPaymentUseCase.settle_pending(timedelta(minutes=2)) == {}

    @pytest.mark.asyncio
    async def test_a_charge_that_stays_pending_is_alerted_once(self, caplog):
        with stars_environment(telegram_user()) as env:
            env.adapty.fail = ADAPTY_DOWN
            await grant_charge(charge_id="stuck-1")
            with caplog.at_level(logging.ERROR):
                for minutes in (5, 20, 40):
                    await GrantStarsPaymentUseCase.settle_pending(timedelta(0), now=now() + timedelta(minutes=minutes))
            markers = [r for r in caplog.records if "STARS_CHARGE_STUCK_PENDING" in r.getMessage()]
            assert len(markers) == 1
            assert "stuck-1" in markers[0].getMessage()
            assert stored_charge(env, "stuck-1").pending_alerted is True

    @pytest.mark.asyncio
    async def test_only_a_charge_that_could_not_be_recorded_is_a_503(self):
        with stars_environment(telegram_user()) as env:
            env.payments.update = AsyncMock(side_effect=ConnectionError("mongo down"))
            response = await grant_charge()
        assert response.errors[0].status == 503

    @pytest.mark.asyncio
    async def test_a_duplicate_key_from_a_concurrent_insert_returns_the_winning_record(self):
        with stars_environment(telegram_user()) as env:
            await grant_charge(charge_id="dup")
            original = env.payments.update

            async def racing(item, spec, upsert=True, custom_update_set=None):
                if custom_update_set and "$setOnInsert" in custom_update_set:
                    raise DuplicateKeyError("E11000 duplicate key error collection: telegram_stars_payments")
                return await original(item, spec, upsert, custom_update_set)

            env.payments.update = racing
            response = await grant_charge(charge_id="dup")
            assert not response.errors
            assert response.value.already_processed is True

    @pytest.mark.asyncio
    async def test_the_heartbeat_runs_the_sweep_once_at_a_time(self):
        from application.heartbeat import bootstrap
        lock = MagicMock()
        lock.acquire = AsyncMock(return_value=False)
        lock.release = AsyncMock()
        with patch.object(bootstrap.DMELock, "create_lock", return_value=lock), \
                patch.object(bootstrap.GrantStarsPaymentUseCase, "settle_pending", new=AsyncMock(return_value={})) as run:
            await bootstrap.TrafficHeartBeat.sweep_telegram_stars()
            run.assert_not_awaited()
            lock.acquire = AsyncMock(return_value=True)
            await bootstrap.TrafficHeartBeat.sweep_telegram_stars()
            run.assert_awaited_once_with(bootstrap.SWEEP_AFTER)
            lock.release.assert_awaited_once()


class TestRefusedCharges:

    @pytest.mark.asyncio
    async def test_a_rejection_is_logged_at_error_with_a_marker_not_only_sent_to_the_herald(self, caplog):
        with stars_environment(telegram_user()) as env, caplog.at_level(logging.ERROR):
            await grant_charge(amount=1)
            assert any("PAID BUT NOT GRANTED" in c.args[0] for c in env.herald.send_server_event.await_args_list)
        assert any("STARS_CHARGE_REJECTED" in r.getMessage() and r.levelno == logging.ERROR for r in caplog.records)

    @pytest.mark.asyncio
    async def test_a_rejected_charge_cannot_be_turned_grantable_by_reporting_a_fitting_amount(self):
        """Paid 1 Star (rejected); the same charge id is then reported with the right amount."""
        with stars_environment(telegram_user()) as env:
            rejected = await grant_charge(charge_id="c1", amount=1)
            assert rejected.errors[0].data["reason"] == "amount_mismatch"
            response = await grant_charge(charge_id="c1", amount=STARS_PRICE)
            assert response.errors[0].data["reason"] == "charge_mismatch"
            assert env.adapty.calls == []
            assert stored_charge(env, "c1").amount_stars == 1

    @pytest.mark.asyncio
    @pytest.mark.parametrize("amount,reason", [(1, "amount_mismatch")])
    async def test_a_wrong_charge_is_rejected_alerted_and_never_registered(self, caplog, amount, reason):
        with stars_environment(telegram_user()) as env, caplog.at_level(logging.ERROR):
            response = await grant_charge(amount=amount)
            assert response.errors[0].status == 409
            assert response.errors[0].data["reason"] == reason
            assert stored_charge(env, "c1").status == StarsPaymentStatus.REFUNDED
            assert stored_charge(env, "c1").reject_reason == reason
            assert env.adapty.calls == []
        assert any("STARS_CHARGE_REJECTED" in r.getMessage() and reason in r.getMessage() for r in caplog.records)

    @pytest.mark.asyncio
    async def test_a_charge_reported_again_with_other_data_changes_nothing(self):
        with stars_environment(telegram_user()) as env:
            await grant_charge(charge_id="c1")
            response = await grant_charge(charge_id="c1", amount=1)
            assert response.errors[0].data["reason"] == "charge_mismatch"
            assert stored_charge(env, "c1").status == StarsPaymentStatus.APPLIED
            assert len(env.adapty.calls) == 1

    @pytest.mark.asyncio
    async def test_an_invoice_of_someone_elses_account_is_refused(self):
        stranger = telegram_user(uuid=uuid4())
        stranger.telegram_id = 999
        with stars_environment(telegram_user()), \
                patch.object(BaseTelegramAuthUseCase, "find_user_by_uuid", new=AsyncMock(return_value=stranger)):
            response = await grant_charge(owner=stranger.uuid)
            assert response.errors[0].data["reason"] == "payload_mismatch"

    @pytest.mark.asyncio
    async def test_an_invoice_of_the_payers_own_deleted_account_is_granted_to_the_current_one(self):
        former = telegram_user(uuid=uuid4())
        former.is_active = False
        with stars_environment(telegram_user()) as env, \
                patch.object(BaseTelegramAuthUseCase, "find_user_by_uuid", new=AsyncMock(return_value=former)):
            response = await grant_charge(owner=former.uuid)
            assert not response.errors
            assert env.adapty.calls[0]["customer_user_id"] == OWNER

    @pytest.mark.asyncio
    async def test_a_charge_on_file_for_another_account_is_rejected_once(self):
        with stars_environment(telegram_user()) as env:
            env.adapty.fail = ADAPTY_DOWN
            await grant_charge(charge_id="c1")
            env.payments.docs["c1"].update(user_id=str(uuid4()))
            env.adapty.fail = None
            response = await grant_charge(charge_id="c1")
            assert response.errors[0].data["reason"] == "other_account"
            assert await GrantStarsPaymentUseCase.settle_pending(timedelta(0)) == {}


class TestUndeliverableChargesAreReturned:
    """Telegram's terms for bots, 6.2.1: a purchase the bot cannot fulfil is returned in full."""

    @pytest.mark.asyncio
    async def test_a_payer_who_never_makes_an_account_gets_the_stars_back(self):
        with stars_environment(None) as env:
            await grant_charge(charge_id="c1")
            counts = await GrantStarsPaymentUseCase.settle_pending(timedelta(0), now=now() + timedelta(hours=2))
            charge = stored_charge(env, "c1")
        assert counts == {"rejected": 1}
        assert charge.status == StarsPaymentStatus.REFUNDED
        assert charge.reject_reason == "no_account"
        env.telegram.return_value.refund_star_payment.assert_awaited_once_with(TELEGRAM_ID, "c1")
        told = env.queued.await_args.args[0]
        assert told.chat_id == TELEGRAM_ID
        assert told.text == notice_text(TelegramNotice.BOT_PAYMENT_REFUNDED, None)

    @pytest.mark.asyncio
    async def test_a_charge_on_file_for_another_account_is_returned(self):
        with stars_environment(telegram_user()) as env:
            env.adapty.fail = ADAPTY_DOWN
            await grant_charge(charge_id="c1")
            env.payments.docs["c1"].update(user_id=str(uuid4()))
            env.adapty.fail = None
            await grant_charge(charge_id="c1")
            assert stored_charge(env, "c1").status == StarsPaymentStatus.REFUNDED

    @pytest.mark.asyncio
    async def test_a_refund_telegram_refuses_is_alerted_and_the_charge_stays_rejected(self, caplog):
        from adapters.telegram.customer_bot import TelegramDeliveryError
        with stars_environment(telegram_user()) as env, caplog.at_level(logging.ERROR):
            env.telegram.return_value.refund_star_payment.side_effect = TelegramDeliveryError("status=400")
            await grant_charge(charge_id="c1", amount=1)
            assert stored_charge(env, "c1").status == StarsPaymentStatus.REJECTED
            assert env.telegram.return_value.refund_star_payment.await_count == 1
        assert any("STARS_REFUND_FAILED" in r.getMessage() for r in caplog.records)

    @pytest.mark.asyncio
    async def test_a_charge_telegram_already_returned_is_marked_refunded(self):
        from adapters.telegram.customer_bot import TelegramDeliveryError
        already = TelegramDeliveryError("status=400")
        already.description = "Bad Request: CHARGE_ALREADY_REFUNDED"
        with stars_environment(telegram_user()) as env:
            env.telegram.return_value.refund_star_payment.side_effect = already
            await grant_charge(charge_id="c1", amount=1)
            assert stored_charge(env, "c1").status == StarsPaymentStatus.REFUNDED

    @pytest.mark.asyncio
    async def test_a_refusal_adapty_made_is_not_returned(self):
        with stars_environment(telegram_user()) as env:
            env.adapty.fail = TestAdaptyRefusingTheTransaction.REFUSED
            await grant_charge(charge_id="c1")
            assert stored_charge(env, "c1").status == StarsPaymentStatus.PENDING
            env.telegram.return_value.refund_star_payment.assert_not_awaited()


class TestThePayerWithoutAnAccount:

    @pytest.mark.asyncio
    async def test_the_charge_is_kept_and_rejected_by_the_sweep_after_an_hour(self):
        with stars_environment(None) as env:
            await grant_charge()
            assert await GrantStarsPaymentUseCase.settle_pending(
                timedelta(0), now=now() + timedelta(minutes=10)) == {"no_account_yet": 1}
            assert await GrantStarsPaymentUseCase.settle_pending(
                timedelta(0), now=now() + timedelta(hours=2)) == {"rejected": 1}
            assert stored_charge(env, "c1").reject_reason == "no_account"
            assert env.adapty.calls == []

    @pytest.mark.asyncio
    async def test_the_webhook_still_ensures_the_account_before_recording(self):
        """The /start race is the webhook's to cover: it creates the account, then the grant registers."""
        from tests.telegram.bot_fakes import bot_environment, handle, payment_update
        with bot_environment(None) as env:
            response = await handle(payment_update(payload(), charge="race"))
            assert response.value.handled in ("payment_granted", "payment_refunded", "payment_pending")
            assert env.user.telegram_id == TELEGRAM_ID

    @pytest.mark.asyncio
    async def test_a_payer_who_deleted_their_account_is_rejected_at_once(self):
        with stars_environment(None) as env:
            await grant_charge()
            with patch.object(BaseTelegramAuthUseCase, "find_deactivated_account",
                              new=AsyncMock(return_value=telegram_user())):
                counts = await GrantStarsPaymentUseCase.settle_pending(timedelta(0), now=now() + timedelta(minutes=5))
            assert counts == {"rejected": 1}
            assert env.accounts.doc is None


class _SlowStore:
    """Wraps a store so every call yields to the event loop first: concurrent requests really interleave."""

    def __init__(self, inner):
        self.inner = inner

    def __getattr__(self, name):
        attribute = getattr(self.inner, name)
        if not asyncio.iscoroutinefunction(attribute):
            return attribute

        async def slow(*args, **kwargs):
            await asyncio.sleep(0.002)
            return await attribute(*args, **kwargs)
        return slow


class TestConcurrentReportsWithRealLocks:

    @needs_redis
    @pytest.mark.asyncio
    async def test_twelve_simultaneous_reports_of_one_charge_register_it_once(self, redis_url):  # noqa: F811
        from redis.asyncio import Redis
        from sdk.lock import Lock
        redis = Redis.from_url(redis_url)

        class RealLocks:
            @classmethod
            def create_lock(cls, resource, timeout=10, blocking=True, blocking_timeout=5):
                return Lock(redis=redis, name=resource, timeout=timeout, blocking=blocking,
                            blocking_timeout=blocking_timeout)

        with stars_environment(telegram_user()) as env:
            with patch(f"{STARS}.registration.DMELock", RealLocks), \
                    patch(f"{STARS}.payments.get_telegram_stars_payment_storage",
                          return_value=_SlowStore(env.payments)):
                responses = await asyncio.gather(*[grant_charge(charge_id="same") for _ in range(12)])
            assert all(not r.errors for r in responses), [r.errors for r in responses if r.errors]
            assert len(env.adapty.calls) == 1
            assert len(env.payments.all()) == 1
        await redis.close()


class TestPrecheck:

    @staticmethod
    async def precheck(**overrides):
        product_id = overrides.pop("product_id", STARS_PRODUCT.id)
        request = PrecheckStarsPaymentRequest(**{
            "telegram_id": TELEGRAM_ID, "invoice_payload": payload(product_id), "total_amount": STARS_PRICE,
            **overrides,
        })
        return (await PrecheckStarsPaymentUseCase().execute(request)).value

    @pytest.mark.asyncio
    async def test_a_free_account_may_buy(self):
        with stars_environment(telegram_user()) as env:
            answer = await self.precheck()
            assert answer.ok is True
            assert answer.reason is None
            assert env.payments.all() == []
            assert env.accounts.writes == 0

    @pytest.mark.asyncio
    async def test_an_expired_subscription_may_buy_again(self):
        with stars_environment(with_subscription(telegram_user(), now() - DAY)):
            assert (await self.precheck()).ok is True

    @pytest.mark.asyncio
    async def test_a_data_pack_may_buy_a_subscription(self):
        user = telegram_user(tier=ProfileTier.CONSUMABLE_ACTIVE)
        with stars_environment(user):
            assert (await self.precheck()).ok is True

    @pytest.mark.asyncio
    @pytest.mark.parametrize("overrides,reason", [
        ({"total_amount": STARS_PRICE - 1}, "amount_mismatch"),
        ({"currency": "EUR"}, "unsupported_currency"),
        ({"product_id": PREMIUM_MONTH.id}, "unknown_product"),
    ])
    async def test_a_wrong_offer_is_refused(self, overrides, reason):
        with stars_environment(telegram_user()):
            answer = await self.precheck(**overrides)
            assert (answer.ok, answer.reason) == (False, reason)
            assert answer.message

    @pytest.mark.asyncio
    async def test_no_account_is_refused(self):
        with stars_environment(None):
            assert (await self.precheck()).reason == "no_account"

    @pytest.mark.asyncio
    async def test_a_stars_subscriber_is_told_it_renews_by_itself(self):
        until = now() + 20 * DAY
        with stars_environment(with_subscription(telegram_user(), until)) as env:
            env.payments.docs["old"] = make_charge(
                "old", adapty_purchase_type="subscription", access_until=until, renews=True,
            ).serialize()
            answer = await self.precheck()
            assert answer.ok is False
            assert answer.reason == "stars_subscribed"
            assert answer.message == self.refusal_text(TelegramNotice.PURCHASE_STARS_SUBSCRIBED, "ru", until)

    @staticmethod
    def refusal_text(notice: TelegramNotice, language: str, until) -> str:
        from usecases.api.subscription.telegram_stars.purchase import RENEW_WINDOW
        return notice_text(notice, language, days=str(RENEW_WINDOW.days), until=local_date(until, language))

    @staticmethod
    def cancelled_period(env, until):
        env.payments.docs["old"] = make_charge(
            "old", adapty_purchase_type="subscription", access_until=until, renews=False,
        ).serialize()

    @pytest.mark.asyncio
    @pytest.mark.parametrize("language", ["ru", "en", "es", "pt"])
    async def test_a_cancelled_stars_subscriber_is_told_when_it_ends_and_when_to_come_back(self, language):
        until = now() + 20 * DAY
        user = with_subscription(telegram_user(), until)
        user.language_code = language
        with stars_environment(user) as env:
            self.cancelled_period(env, until)
            answer = await self.precheck()
        assert answer.ok is False
        assert answer.reason == "stars_cancelled"
        assert answer.message == self.refusal_text(TelegramNotice.PURCHASE_STARS_CANCELLED, language, until)

    @pytest.mark.asyncio
    async def test_a_cancelled_stars_subscriber_may_subscribe_again_in_the_last_days(self):
        from usecases.api.subscription.telegram_stars.purchase import RENEW_WINDOW
        until = now() + RENEW_WINDOW - timedelta(hours=2)
        with stars_environment(with_subscription(telegram_user(), until)) as env:
            self.cancelled_period(env, until)
            assert (await self.precheck()).ok is True

    @pytest.mark.asyncio
    async def test_a_yearly_product_is_not_sold_even_with_the_old_config(self):
        answer = None
        with stars_environment(telegram_user()):
            answer = await self.precheck(product_id=BASIC_YEAR.id, total_amount=STARS_PRICES[BASIC_YEAR.id])
        assert (answer.ok, answer.reason) == (False, "unknown_product")

    @pytest.mark.asyncio
    async def test_an_active_subscription_from_another_store_is_refused_before_being_charged(self):
        user = telegram_user(tier=ProfileTier.SUBSCRIPTION, active_until=now() + DAY, access_level_id="basic")
        with stars_environment(user):
            answer = await self.precheck()
            assert answer.ok is False
            assert answer.reason == "already_subscribed"
            expected = self.refusal_text(TelegramNotice.PURCHASE_ALREADY_SUBSCRIBED, "ru", user.tier.active_until)
            assert answer.message == expected

    @pytest.mark.asyncio
    async def test_a_lifetime_account_is_refused(self):
        with stars_environment(telegram_user(tier=ProfileTier.LIFETIME)):
            assert (await self.precheck()).reason == "lifetime"

    @pytest.mark.asyncio
    async def test_a_banned_account_is_refused(self):
        with stars_environment(telegram_user(is_suspended=True)):
            assert (await self.precheck()).reason == "account_suspended"

    @pytest.mark.asyncio
    async def test_an_account_that_has_not_accepted_the_policies_is_refused(self):
        user = telegram_user()
        user.legal_info.is_accepted_bandwidth_policy = False
        with stars_environment(user):
            assert (await self.precheck()).reason == "policies_not_accepted"


class TestNoDoubleSubscriptions:
    """A second Stars subscription is refused while one still renews; an invoice is paid once."""

    @staticmethod
    def recorded(env, charge_id: str, **fields) -> None:
        values = dict(is_recurring=True, subscription_expires_at=now() + 20 * DAY, invoice_payload=f"old-{charge_id}")
        values.update(fields)
        env.payments.docs[charge_id] = make_charge(charge_id, **values).serialize()

    @pytest.mark.asyncio
    async def test_a_payment_still_being_registered_is_an_open_subscription(self):
        with stars_environment(telegram_user()) as env:
            self.recorded(env, "p1", status=StarsPaymentStatus.PENDING, adapty_transaction_id=None)
            answer = await TestPrecheck.precheck()
        assert answer.ok is False
        assert answer.reason == "stars_subscription_open"

    @pytest.mark.asyncio
    async def test_a_renewing_subscription_of_the_same_telegram_user_on_another_account_is_open(self):
        with stars_environment(telegram_user()) as env:
            self.recorded(env, "p1", user_id=str(uuid4()), renews=True)
            answer = await TestPrecheck.precheck()
        assert answer.reason == "stars_subscription_open"

    @pytest.mark.asyncio
    async def test_a_cancelled_or_ended_subscription_is_not_open(self):
        with stars_environment(telegram_user()) as env:
            self.recorded(env, "cancelled", renews=False)
            self.recorded(env, "ended", renews=True, subscription_expires_at=now() - DAY)
            answer = await TestPrecheck.precheck()
        assert answer.ok is True

    @pytest.mark.asyncio
    async def test_the_invoice_link_is_refused_too(self):
        from tests.telegram.bot_fakes import create_invoice
        with stars_environment(telegram_user()) as env:
            self.recorded(env, "p1", status=StarsPaymentStatus.PENDING, adapty_transaction_id=None)
            response, client = await create_invoice(env)
        assert response.value.ok is False
        assert response.value.reason == "stars_subscription_open"
        client.return_value.create_invoice_link.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_a_paid_invoice_is_not_paid_again(self):
        with stars_environment(telegram_user()) as env:
            self.recorded(env, "p1", is_recurring=False, invoice_payload=payload(), status=StarsPaymentStatus.REJECTED)
            answer = await TestPrecheck.precheck()
        assert answer.ok is False
        assert answer.reason == "invoice_already_paid"
        assert answer.message == notice_text(TelegramNotice.PURCHASE_UNAVAILABLE, "ru")
