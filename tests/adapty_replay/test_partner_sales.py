"""Partner sales through the whole webhook: payments of an account that entered a partner's code, a refund."""
from datetime import timedelta
from decimal import Decimal

import pytest
from duality_config.catalog import Store

from model.account.account import ProfileTier
from model.partner import PartnerSale, PartnerSaleKind
from tests.adapty_replay.conftest import NOW, in_days
from tests.fakes.catalog import BASIC_MONTH
from tests.partner.partners import CAMPAIGN, entered_code

STORE = Store.APP_STORE.value
NET = 5.83


def stored_sales(webhook) -> list[PartnerSale]:
    return [PartnerSale.model_validate(doc) for doc in webhook.database[PartnerSale.identity()].docs]


@pytest.mark.asyncio
class TestPartnerSalesThroughTheWebhook:

    async def test_a_partners_subscriber_is_its_sale_once_and_its_refund_takes_it_back(self, webhook):
        entered_code(webhook.database, webhook.env.user_id, NOW - timedelta(days=2))
        webhook.database.adapty.total_revenue_usd = Decimal(str(BASIC_MONTH.price_usd))

        await webhook.subscription("subscription_started", STORE, BASIC_MONTH, in_days(30), event_id="evt-buy",
                                   net_revenue_usd=NET)
        await webhook.subscription("subscription_started", STORE, BASIC_MONTH, in_days(30), event_id="evt-buy",
                                   net_revenue_usd=NET)
        await webhook.subscription("subscription_renewed", STORE, BASIC_MONTH, in_days(60), "tx-2",
                                   event_id="evt-renew", net_revenue_usd=NET)
        await webhook.subscription("subscription_refunded", STORE, BASIC_MONTH, in_days(30), event_id="evt-refund",
                                   net_revenue_usd=-NET)

        first, second, refund = stored_sales(webhook)
        assert (first.kind, first.campaign_id, first.user_id) == (PartnerSaleKind.SALE, CAMPAIGN, webhook.env.user_id)
        assert first.revenue.net_revenue_usd == Decimal(str(NET))
        assert [(sale.transaction_id, sale.payment_number) for sale in (first, second)] == [("tx-1", 1), ("tx-2", 2)]
        assert (refund.kind, refund.transaction_id, refund.share_usd) == (PartnerSaleKind.REFUND, "tx-1",
                                                                          -first.share_usd)

    async def test_a_subscriber_without_a_partners_code_is_no_sale(self, webhook):
        await webhook.subscribe(STORE)

        assert stored_sales(webhook) == []


@pytest.mark.asyncio
class TestPremiumTrialThroughTheWebhook:
    """A partner's premium trial reaches the webhook as a voucher-store period at 0: a tier, nobody's sale."""

    async def test_it_writes_premium_and_is_no_sale_and_no_referrers_reward(self, webhook):
        from uuid import uuid4
        from model.partner import premium_trial_transaction_id
        from model.referral.deferred_reward import DeferredReferrerReward, DeferredRewardStatus
        from tests.fakes.catalog import PREMIUM_MONTH

        entered_code(webhook.database, webhook.env.user_id, NOW - timedelta(minutes=1))
        # The account entered a person's referral code too: its referrer's reward awaits a paid purchase.
        awaiting = DeferredReferrerReward(referrer_id=uuid4(), referred_id=webhook.env.user_id, reward_package_id="x",
                                          premium_days=30, status=DeferredRewardStatus.AWAITING_PAYMENT)
        webhook.database[DeferredReferrerReward.identity()].docs.append(awaiting.serialize())
        transaction = premium_trial_transaction_id(webhook.env.user_id)
        until = in_days(30)
        webhook.record_purchase(transaction, "premium", until)

        store = Store.VOUCHER.value
        await webhook.subscription("subscription_started", store, PREMIUM_MONTH, until, transaction,
                                   price_usd=0, proceeds_usd=0, net_revenue_usd=0)
        await webhook.access_level(store, PREMIUM_MONTH, "premium", True, until, transaction,
                                   original_transaction_id=transaction, will_renew=False)

        assert webhook.tier["tier"] == ProfileTier.SUBSCRIPTION.value
        assert webhook.tier["access_level_id"] == "premium" and webhook.active_until == until
        assert stored_sales(webhook) == []
        (reward,) = webhook.database[DeferredReferrerReward.identity()].docs
        assert reward["status"] == DeferredRewardStatus.AWAITING_PAYMENT.value

        # After the 30 days the account is on the free plan again.
        await webhook.subscription("subscription_expired", store, PREMIUM_MONTH, until, transaction)
        await webhook.access_level(store, PREMIUM_MONTH, "premium", False, until, transaction,
                                   original_transaction_id=transaction, will_renew=False)

        assert webhook.tier["tier"] == ProfileTier.FREE.value and webhook.tier["access_level_id"] is None
