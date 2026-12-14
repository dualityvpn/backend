"""
Taking a Telegram Stars purchase back (REFUNDED, or VOID by hand): the refund is
registered in Adapty on the same transaction, whose webhook then ends the access.
"""
import logging
from unittest.mock import AsyncMock, patch

import pytest

from tests.telegram.telegram_fakes import (
    STARS_PRICE, TELEGRAM_ID, grant_charge, payload, stars_environment, stored_charge, telegram_user, void_charge,
    with_subscription,
)
from model.payments.telegram_stars import StarsPaymentStatus
from sdk.usecase import ApplicationError


class TestRefundsGoThroughAdapty:

    @pytest.mark.asyncio
    @pytest.mark.parametrize("refunded,status", [(True, StarsPaymentStatus.REFUNDED), (False, StarsPaymentStatus.VOID)])
    async def test_a_registered_charge_is_refunded_on_its_own_adapty_transaction(self, refunded, status):
        with stars_environment(telegram_user()) as env:
            await grant_charge(charge_id="c1")
            response = await void_charge("c1", refunded)
            assert not response.errors, response.errors
            assert (response.value.status, response.value.refunded_in_adapty) == (status.value, True)
            purchase, refund = env.adapty.calls
            assert refund["store_transaction_id"] == purchase["store_transaction_id"] == "c1"
            assert refund["store"] == "telegram_stars"
            assert refund["refunded_at"] is not None
            assert refund["cancellation_reason"] == "refund"
            assert refund["purchased_at"] == purchase["purchased_at"]
            assert stored_charge(env, "c1").status == status

    @pytest.mark.asyncio
    async def test_a_charge_never_registered_is_only_marked_and_the_sweep_leaves_it(self):
        from datetime import timedelta
        from usecases.api.subscription.telegram_stars.grant import GrantStarsPaymentUseCase
        with stars_environment(telegram_user()) as env:
            env.adapty.fail = ApplicationError(status=503, message="down", error_source="adapty")
            await grant_charge(charge_id="c1")
            env.adapty.fail = None
            response = await void_charge("c1")
            assert response.value.refunded_in_adapty is False
            assert env.adapty.calls == []
            assert await GrantStarsPaymentUseCase.settle_pending(timedelta(0)) == {}
            assert env.adapty.calls == []

    @pytest.mark.asyncio
    async def test_adapty_down_leaves_the_charge_as_it_was_for_a_retry(self):
        with stars_environment(telegram_user()) as env:
            await grant_charge(charge_id="c1")
            env.adapty.fail = ApplicationError(status=503, message="down", error_source="adapty")
            response = await void_charge("c1")
            assert response.errors[0].status == 503
            assert stored_charge(env, "c1").status == StarsPaymentStatus.APPLIED

    @pytest.mark.asyncio
    async def test_a_refunded_charge_reported_again_is_not_granted(self):
        with stars_environment(telegram_user()):
            await grant_charge(charge_id="c1")
            await void_charge("c1")
            response = await grant_charge(charge_id="c1")
            assert response.errors[0].status == 409
            assert response.errors[0].data["reason"] == "charge_closed"

    @pytest.mark.asyncio
    async def test_the_admin_refund_returns_the_stars_first(self):
        with stars_environment(telegram_user()) as env:
            await grant_charge(charge_id="c1")
            response = await void_charge("c1", refund_in_telegram=True)
            assert not response.errors
            env.telegram.return_value.refund_star_payment.assert_awaited_once_with(TELEGRAM_ID, "c1")
            assert env.adapty.calls[-1]["refunded_at"] is not None
            assert stored_charge(env, "c1").status == StarsPaymentStatus.REFUNDED

    @pytest.mark.asyncio
    async def test_the_admin_refund_changes_nothing_when_telegram_does_not_return_the_stars(self):
        from adapters.telegram.customer_bot import TelegramDeliveryError
        with stars_environment(telegram_user()) as env:
            await grant_charge(charge_id="c1")
            env.telegram.return_value.refund_star_payment.side_effect = TelegramDeliveryError("timeout")
            response = await void_charge("c1", refund_in_telegram=True)
            assert response.errors[0].status == 502
            assert len(env.adapty.calls) == 1
            assert stored_charge(env, "c1").status == StarsPaymentStatus.APPLIED

    @pytest.mark.asyncio
    async def test_telegrams_report_of_our_own_refund_changes_nothing(self):
        with stars_environment(telegram_user()) as env:
            await grant_charge(charge_id="c1")
            await void_charge("c1", refund_in_telegram=True)
            calls = len(env.adapty.calls)
            again = await void_charge("c1")
            assert not again.errors
            assert again.value.status == StarsPaymentStatus.REFUNDED.value
            assert len(env.adapty.calls) == calls
            assert env.telegram.return_value.refund_star_payment.await_count == 1

    def test_the_admin_endpoint_asks_for_the_telegram_refund(self):
        from unittest.mock import AsyncMock, patch
        from application.web.endpoints import admin as admin_endpoints
        with patch.object(admin_endpoints.VoidStarsPaymentUseCase, "execute", new=AsyncMock()) as execute, \
                patch.object(admin_endpoints.RestApiInterface, "make_response"):
            import asyncio
            asyncio.run(admin_endpoints.void_stars_payment(charge_id="c1", refunded=True, _=None))
        request = execute.await_args.args[0]
        assert request.refund_in_telegram is True

    @pytest.mark.asyncio
    async def test_an_unknown_charge(self):
        with stars_environment(telegram_user()):
            assert (await void_charge("nope")).errors[0].status == 404

    def test_the_admin_endpoint_needs_the_admin_credential(self):
        from fastapi import FastAPI
        from fastapi.testclient import TestClient
        from application.web.endpoints import admin
        app = FastAPI()
        app.include_router(admin.router_v1)
        assert TestClient(app).post("/v1/admin/telegram/stars/payments/c1/void", json={}).status_code == 401


class TestTelegramRefunds:

    @pytest.mark.asyncio
    async def test_a_refunded_payment_message_takes_the_charge_back(self):
        from tests.telegram.bot_fakes import bot_environment, handle, message_update
        with bot_environment(telegram_user()) as env:
            await grant_charge(charge_id="tg-r")
            update = message_update(refunded_payment={
                "currency": "XTR", "total_amount": STARS_PRICE, "invoice_payload": payload(),
                "telegram_payment_charge_id": "tg-r",
            })
            response = await handle(update)
            assert response.value.handled == "refund_recorded"
            assert env.payments.all()[0].status == StarsPaymentStatus.REFUNDED
            assert env.adapty.calls[-1]["refunded_at"] is not None

    @pytest.mark.asyncio
    async def test_a_refund_of_an_unknown_charge_is_reported_and_accepted(self, caplog):
        from tests.telegram.bot_fakes import bot_environment, handle, message_update
        with bot_environment(telegram_user()), caplog.at_level(logging.ERROR):
            response = await handle(message_update(refunded_payment={
                "currency": "XTR", "total_amount": STARS_PRICE, "invoice_payload": payload(),
                "telegram_payment_charge_id": "never-seen",
            }))
        assert not response.errors
        assert response.value.handled == "refund_not_applied"
        assert any("STARS_REFUND_NOT_APPLIED" in r.getMessage() for r in caplog.records)

    @pytest.mark.asyncio
    async def test_a_transient_failure_of_a_refund_makes_telegram_deliver_it_again(self):
        from tests.telegram.bot_fakes import bot_environment, handle, message_update
        from sdk.usecase import ApplicationError
        from sdk.usecase.use_case import BaseUseCaseResponse
        failing = BaseUseCaseResponse.build_from_exception(ApplicationError(status=500, message="lock"))
        with bot_environment(telegram_user()), \
                patch("usecases.api.telegram_bot.webhook.VoidStarsPaymentUseCase.execute",
                      new=AsyncMock(return_value=failing)):
            update = message_update(refunded_payment={"currency": "XTR", "total_amount": STARS_PRICE,
                                                      "invoice_payload": payload(), "telegram_payment_charge_id": "x"})
            response = await handle(update)
            assert response.errors
            assert response.errors[0].status == 503
            again = await handle(update)
            assert again.errors, "not marked handled: the redelivery is processed"

    @pytest.mark.asyncio
    @pytest.mark.parametrize("sender", [None, {"id": 777, "is_bot": True}])
    async def test_a_refund_message_without_a_human_sender_is_still_handled(self, sender):
        from tests.telegram.bot_fakes import bot_environment, handle
        with bot_environment(telegram_user()) as env:
            await grant_charge(charge_id="tg-r")
            message = {"message_id": 1, "date": 1, "chat": {"id": TELEGRAM_ID, "type": "private"},
                       "refunded_payment": {"currency": "XTR", "total_amount": STARS_PRICE,
                                            "invoice_payload": payload(),
                                            "telegram_payment_charge_id": "tg-r"}}
            if sender:
                message["from"] = sender
            response = await handle({"update_id": 99001 + (1 if sender else 0), "message": message})
            assert response.value.handled == "refund_recorded"
            assert stored_charge(env, "tg-r").status == StarsPaymentStatus.REFUNDED


class TestARefundEndsTheTier:
    """The production sequence of 16 Oct: refused by Adapty, re-queued, registered, then refunded by the admin."""

    GRACE_REFUSED = ApplicationError(
        status=400, error_source="adapty",
        message='Adapty API error: {"errors":[{"source":"data","errors":["If grace_period_expires_at is specified, '
                'billing_issue_detected_at must also be specified."]}],"error_code":"grace_period_billing_error"}',
    )

    @staticmethod
    def written_by_adaptys_webhook(env, charge) -> None:
        """The tier our handler writes for a renewing period: its end plus our renewal grace."""
        from usecases.api.subscription.adapty_purchase import RENEWAL_GRACE
        env.accounts.doc["tier"] = with_subscription(env.user, charge.access_until + RENEWAL_GRACE).serialize()["tier"]

    @pytest.mark.asyncio
    async def test_refused_requeued_registered_then_refunded_is_free(self):
        from datetime import timedelta
        from model.account.account import ProfileTier
        from usecases.api.subscription.telegram_stars.grant import GrantStarsPaymentUseCase
        from tests.telegram.telegram_fakes import now
        with stars_environment(telegram_user()) as env:
            env.adapty.fail = self.GRACE_REFUSED
            await grant_charge(charge_id="c1")
            env.adapty.fail = None
            assert await GrantStarsPaymentUseCase.settle_pending(
                timedelta(0), now=now() + timedelta(minutes=40)) == {"applied": 1}
            self.written_by_adaptys_webhook(env, stored_charge(env, "c1"))
            assert env.user.tier.tier == ProfileTier.SUBSCRIPTION
            response = await void_charge("c1", refund_in_telegram=True)
            assert not response.errors
            user = env.user
        assert stored_charge(env, "c1").status == StarsPaymentStatus.REFUNDED
        assert user.tier.tier == ProfileTier.FREE
        assert user.tier.access_level_id is None

    @pytest.mark.asyncio
    async def test_a_void_leaves_a_tier_another_purchase_wrote(self):
        from model.account.account import ProfileTier
        from tests.telegram.telegram_fakes import DAY, now
        with stars_environment(telegram_user()) as env:
            await grant_charge(charge_id="c1")
            env.accounts.doc["tier"] = with_subscription(env.user, now() + 300 * DAY, "premium").serialize()["tier"]
            await void_charge("c1", refunded=False)
            assert env.user.tier.tier == ProfileTier.SUBSCRIPTION
            assert env.user.tier.access_level_id == "premium"

