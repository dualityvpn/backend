"""
An account whose first paid purchase came within the window after it entered a partner's code is the partner's for
good: each of its payments is a sale, numbered, with the full share for the first ones and the later share after.
A refund takes the sale back with its share. Once per transaction.
"""
from datetime import timedelta
from decimal import Decimal
from uuid import uuid4

import pytest
from duality_config.catalog import InstalledConfig, Store

from model.partner import PartnerSaleKind, SaleRevenue, attributed_entry
from model.referral import CodeType
from model.voucher import VoucherKey, VoucherStatus
from tests.fakes.catalog import PAYMENT_METHOD_STORE
from tests.partner.partners import (CAMPAIGN, NOT_A_PARTNER, NOW, OTHER_CAMPAIGN, REVENUE, entered_code,
                                   partner_database, partner_terms, stored_accounts, stored_sales, webhook, window)
from usecases.api.partner.models import PartnerEventKind
from tests.voucher.vouchers import a_voucher
from usecases.api.partner.record_sale import RecordPartnerSaleUseCase

# What reaches us of a Google Play purchase Adapty reports with zero amounts.
NOTHING = SaleRevenue(price_usd=Decimal(0), proceeds_usd=Decimal(0), net_revenue_usd=Decimal(0))


async def record(request):
    return await RecordPartnerSaleUseCase().execute(request)


def share(revenue: SaleRevenue, percent: float) -> Decimal:
    return (revenue.net_revenue_usd * Decimal(str(percent)) / 100).quantize(Decimal("0.01"))


class TestAttribution:

    def test_the_latest_entry_within_the_window_before_the_first_purchase_wins(self):
        user_id = uuid4()
        with partner_database() as database:
            older = entered_code(database, user_id, NOW - timedelta(days=3), campaign_id=OTHER_CAMPAIGN)
            latest = entered_code(database, user_id, NOW - timedelta(days=1))
            after = entered_code(database, user_id, NOW + timedelta(minutes=1), campaign_id="creator_late")

        assert attributed_entry([older, latest, after], NOW, window()) == latest

    def test_an_entry_older_than_the_window_or_after_the_purchase_is_none(self):
        user_id = uuid4()
        with partner_database() as database:
            stale = entered_code(database, user_id, NOW - window() - timedelta(seconds=1))
            later = entered_code(database, user_id, NOW + timedelta(seconds=1))

        assert attributed_entry([stale, later], NOW, window()) is None
        assert attributed_entry([], NOW, window()) is None


@pytest.mark.asyncio
class TestFirstPurchase:

    async def test_a_first_purchase_within_the_window_makes_the_account_the_partners(self):
        user_id = uuid4()
        with partner_database() as database:
            entry = entered_code(database, user_id, NOW - window())
            response = await record(webhook(user_id))

        (sale,) = stored_sales(database)
        (account,) = stored_accounts(database)
        assert (account.user_id, account.campaign_id, account.referral_record_id) == (user_id, CAMPAIGN, entry.uuid)
        assert response.value.campaign_id == CAMPAIGN and response.value.entry_id == sale.uuid
        assert (sale.campaign_id, sale.user_id, sale.kind, sale.revenue) == (CAMPAIGN, user_id, PartnerSaleKind.SALE,
                                                                           REVENUE)
        assert (sale.transaction_id, sale.occurred_ts, sale.referral_record_id) == ("tx-1", int(NOW.timestamp()),
                                                                                    entry.uuid)

    async def test_the_latest_partner_before_the_first_purchase_gets_the_account(self):
        user_id = uuid4()
        with partner_database() as database:
            entered_code(database, user_id, NOW - timedelta(days=5), campaign_id=OTHER_CAMPAIGN)
            entered_code(database, user_id, NOW - timedelta(days=2))
            await record(webhook(user_id))

        assert [sale.campaign_id for sale in stored_sales(database)] == [CAMPAIGN]

    @pytest.mark.parametrize("entered", [None, "stale", "after"])
    async def test_a_first_purchase_without_an_entry_in_the_window_makes_the_account_no_partners(self, entered):
        user_id = uuid4()
        with partner_database() as database:
            if entered == "stale":
                entered_code(database, user_id, NOW - window() - timedelta(minutes=1))
            if entered == "after":
                entered_code(database, user_id, NOW + timedelta(minutes=1))
            response = await record(webhook(user_id))

        assert response.value.campaign_id is None
        assert stored_sales(database) == []
        assert [account.campaign_id for account in stored_accounts(database)] == [None]

    async def test_a_code_entered_after_the_first_purchase_never_attributes_the_account(self):
        user_id = uuid4()
        with partner_database() as database:
            await record(webhook(user_id))
            entered_code(database, user_id, NOW + timedelta(days=1))
            await record(webhook(user_id, at=NOW + timedelta(days=2), transaction_id="tx-2"))

        assert stored_sales(database) == []

    async def test_only_campaigns_with_the_prefix_are_partners(self):
        user_id = uuid4()
        with partner_database() as database:
            entered_code(database, user_id, NOW - timedelta(days=1), campaign_id=NOT_A_PARTNER)
            entered_code(database, user_id, NOW - timedelta(days=1), code_type=CodeType.USER_REFERRAL,
                         campaign_id=None)
            await record(webhook(user_id))

        assert stored_sales(database) == []

    async def test_a_renewal_without_a_decision_means_the_account_paid_before(self):
        user_id = uuid4()
        with partner_database() as database:
            entered_code(database, user_id, NOW - timedelta(days=1))
            await record(webhook(user_id, PartnerEventKind.RENEWAL))
            await record(webhook(user_id, at=NOW + timedelta(days=1), transaction_id="tx-2"))

        assert stored_sales(database) == []
        assert [account.campaign_id for account in stored_accounts(database)] == [None]

    @pytest.mark.parametrize("fields", [{"production": False}, {"store": Store.VOUCHER.value}])
    async def test_a_sandbox_or_voucher_payment_is_nothing_and_decides_nothing(self, fields):
        user_id = uuid4()
        with partner_database() as database:
            entered_code(database, user_id, NOW - timedelta(days=1))
            await record(webhook(user_id, **fields))

        assert stored_sales(database) == [] and stored_accounts(database) == []


@pytest.mark.asyncio
class TestFirstPaidPurchaseEver:
    """The profile Adapty holds, read after the purchase, says whether the account ever paid before."""

    @pytest.mark.parametrize("earlier", [Decimal("4.99"), Decimal("0.01")])
    async def test_an_account_that_paid_before_is_no_partners(self, earlier):
        """The total goes beyond this purchase's price by the earlier payment."""
        user_id = uuid4()
        with partner_database(profile_revenue_usd=REVENUE.price_usd + earlier) as database:
            entered_code(database, user_id, NOW - timedelta(days=1))
            await record(webhook(user_id))
            await record(webhook(user_id, at=NOW + timedelta(days=1), transaction_id="tx-2"))

        assert stored_sales(database) == []
        assert [account.campaign_id for account in stored_accounts(database)] == [None]

    @pytest.mark.parametrize("total", [REVENUE.price_usd, REVENUE.proceeds_usd, REVENUE.net_revenue_usd],
                             ids=["gross", "proceeds", "net"])
    async def test_a_total_of_this_purchase_alone_gross_or_net_is_a_first_purchase(self, total):
        user_id = uuid4()
        with partner_database(profile_revenue_usd=total) as database:
            entered_code(database, user_id, NOW - timedelta(days=1))
            await record(webhook(user_id))

        assert [sale.campaign_id for sale in stored_sales(database)] == [CAMPAIGN]

    async def test_rounding_of_adaptys_revenue_is_no_earlier_payment(self):
        user_id = uuid4()
        with partner_database(profile_revenue_usd=REVENUE.price_usd + Decimal("0.004")) as database:
            entered_code(database, user_id, NOW - timedelta(days=1))
            await record(webhook(user_id))

        assert [sale.campaign_id for sale in stored_sales(database)] == [CAMPAIGN]

    async def test_a_redeemed_voucher_is_no_earlier_payment(self):
        user_id = uuid4()
        nominal = Decimal(str(InstalledConfig.voucher().reported_price))
        with partner_database(profile_revenue_usd=REVENUE.price_usd + nominal * 2) as database:
            for _ in range(2):
                voucher = a_voucher(status=VoucherStatus.REDEEMED, redeemed_by=user_id)
                database[VoucherKey.identity()].docs.append(voucher.serialize())
            entered_code(database, user_id, NOW - timedelta(days=1))
            await record(webhook(user_id))

        assert [sale.campaign_id for sale in stored_sales(database)] == [CAMPAIGN]

    async def test_without_a_profile_nothing_is_decided_so_the_webhook_can_be_replayed(self):
        user_id = uuid4()
        with partner_database(profile_revenue_usd=None) as database:
            entered_code(database, user_id, NOW - timedelta(days=1))
            response = await record(webhook(user_id))

        assert response.has_errors() and response.get_error().status == 502
        assert stored_accounts(database) == [] and stored_sales(database) == []

    async def test_adapty_is_asked_only_about_an_account_with_a_partners_code(self):
        with partner_database() as database:
            await record(webhook(uuid4()))
            entered_code(database, user_id := uuid4(), NOW - timedelta(days=1))
            await record(webhook(user_id, transaction_id="tx-2"))
            await record(webhook(user_id, at=NOW + timedelta(days=1), transaction_id="tx-3"))

        assert database.adapty.reads == 1


@pytest.mark.asyncio
class TestPaymentsWithoutRevenue:

    async def test_a_payment_without_net_revenue_is_recorded_without_a_number_or_share(self):
        terms = InstalledConfig.partners()
        user_id = uuid4()
        with partner_database(profile_revenue_usd=Decimal(0)) as database:
            entered_code(database, user_id, NOW - timedelta(days=1))
            await record(webhook(user_id, revenue=NOTHING, transaction_id="tx-zero"))
            await record(webhook(user_id, at=NOW + timedelta(minutes=5), transaction_id="tx-paid"))

        zero, paid = stored_sales(database)
        assert (zero.transaction_id, zero.payment_number, zero.share_percent, zero.share_usd) == (
            "tx-zero", None, 0.0, Decimal("0.00"))
        assert (paid.transaction_id, paid.payment_number, paid.share_percent) == ("tx-paid", 1,
                                                                                 terms.full_share_percent)

    async def test_its_refund_takes_back_nothing(self):
        user_id = uuid4()
        with partner_database(profile_revenue_usd=Decimal(0)) as database:
            entered_code(database, user_id, NOW - timedelta(days=1))
            await record(webhook(user_id, revenue=NOTHING))
            await record(webhook(user_id, PartnerEventKind.REFUND))

        _, refund = stored_sales(database)
        assert (refund.kind, refund.payment_number, refund.share_usd) == (PartnerSaleKind.REFUND, None,
                                                                          Decimal("0.00"))


@pytest.mark.asyncio
class TestPayments:

    async def test_the_first_payments_get_the_full_share_and_later_ones_the_later_share(self):
        terms = InstalledConfig.partners()
        user_id = uuid4()
        payments = terms.full_share_payments + 2
        with partner_database() as database:
            entered_code(database, user_id, NOW - timedelta(days=1))
            await record(webhook(user_id))
            for number in range(2, payments + 1):
                at = NOW + window() * number  # long after the window: the account stays the partner's
                await record(webhook(user_id, PartnerEventKind.RENEWAL, at=at, transaction_id=f"tx-{number}"))

        sales = stored_sales(database)
        assert [sale.payment_number for sale in sales] == list(range(1, payments + 1))
        expected = [terms.full_share_percent] * terms.full_share_payments + [terms.later_share_percent] * 2
        assert [sale.share_percent for sale in sales] == expected
        assert [sale.share_usd for sale in sales] == [share(REVENUE, percent) for percent in expected]
        assert {sale.campaign_id for sale in sales} == {CAMPAIGN}

    async def test_a_new_purchase_after_the_window_stays_with_the_partner(self):
        user_id = uuid4()
        with partner_database() as database:
            entered_code(database, user_id, NOW - timedelta(days=1))
            entered_code(database, user_id, NOW + timedelta(days=1), campaign_id=OTHER_CAMPAIGN)
            await record(webhook(user_id))
            await record(webhook(user_id, at=NOW + window() * 3, transaction_id="tx-2"))

        assert [(sale.campaign_id, sale.payment_number) for sale in stored_sales(database)] == [(CAMPAIGN, 1),
                                                                                              (CAMPAIGN, 2)]

    async def test_the_shares_follow_the_catalogue(self):
        user_id = uuid4()
        with partner_terms(full_share_payments=0, later_share_percent=12.5), partner_database() as database:
            entered_code(database, user_id, NOW - timedelta(days=1))
            await record(webhook(user_id))

        (sale,) = stored_sales(database)
        assert (sale.share_percent, sale.share_usd) == (12.5, share(REVENUE, 12.5))

    async def test_a_retried_webhook_records_the_sale_once(self):
        user_id = uuid4()
        with partner_database() as database:
            entered_code(database, user_id, NOW - timedelta(days=1))
            first = await record(webhook(user_id))
            again = await record(webhook(user_id))

        (sale,) = stored_sales(database)
        assert first.value.entry_id == again.value.entry_id == sale.uuid
        assert sale.payment_number == 1 and len(stored_accounts(database)) == 1

    async def test_a_partners_payment_without_amounts_is_an_error(self):
        user_id = uuid4()
        with partner_database() as database:
            entered_code(database, user_id, NOW - timedelta(days=1))
            response = await record(webhook(user_id, revenue=None))

        assert response.has_errors() and response.get_error().status == 422
        assert stored_sales(database) == []


@pytest.mark.asyncio
class TestAcrossStores:

    async def test_payments_in_any_store_are_numbered_in_order(self):
        terms = InstalledConfig.partners()
        user_id = uuid4()
        stores = [Store.APP_STORE.value, Store.STRIPE.value, Store.PLAY_STORE.value, Store.TELEGRAM_STARS.value,
                  PAYMENT_METHOD_STORE]
        with partner_database() as database:
            entered_code(database, user_id, NOW - timedelta(days=1))
            for number, store in enumerate(stores, start=1):
                kind = PartnerEventKind.PURCHASE if number % 2 else PartnerEventKind.RENEWAL
                await record(webhook(user_id, kind, at=NOW + window() * (number - 1), transaction_id=f"tx-{number}",
                                     store=store))

        sales = stored_sales(database)
        assert [(sale.store, sale.payment_number) for sale in sales] == [
            (store, number) for number, store in enumerate(stores, start=1)]
        assert [sale.share_percent for sale in sales] == [terms.share_percent(number)
                                                          for number in range(1, len(stores) + 1)]


@pytest.mark.asyncio
class TestRefunds:

    async def test_a_refund_of_the_first_payment_after_the_second_changes_no_number(self):
        terms = InstalledConfig.partners()
        user_id = uuid4()
        with partner_database() as database:
            entered_code(database, user_id, NOW - timedelta(days=1))
            await record(webhook(user_id, transaction_id="tx-1"))
            await record(webhook(user_id, PartnerEventKind.RENEWAL, at=NOW + window(), transaction_id="tx-2"))
            await record(webhook(user_id, PartnerEventKind.REFUND, at=NOW + window() * 2, transaction_id="tx-1"))
            await record(webhook(user_id, PartnerEventKind.RENEWAL, at=NOW + window() * 3, transaction_id="tx-3"))

        first, second, refund, third = stored_sales(database)
        assert [(sale.transaction_id, sale.kind, sale.payment_number) for sale in (first, second, refund, third)] == [
            ("tx-1", PartnerSaleKind.SALE, 1), ("tx-2", PartnerSaleKind.SALE, 2),
            ("tx-1", PartnerSaleKind.REFUND, 1), ("tx-3", PartnerSaleKind.SALE, 3)]
        assert refund.share_usd == -first.share_usd and refund.share_percent == first.share_percent
        assert third.share_percent == terms.share_percent(3)


    async def test_a_refund_takes_back_the_sales_amounts_and_share(self):
        user_id = uuid4()
        with partner_database() as database:
            entered_code(database, user_id, NOW - timedelta(days=1))
            await record(webhook(user_id))
            refunded_at = NOW + window() * 2
            response = await record(webhook(user_id, PartnerEventKind.REFUND, at=refunded_at, revenue=None))

        sale, refund = stored_sales(database)
        assert response.value.entry_id == refund.uuid
        assert (refund.kind, refund.campaign_id, refund.transaction_id) == (PartnerSaleKind.REFUND, CAMPAIGN, "tx-1")
        assert refund.revenue == REVENUE.negated()
        assert (refund.payment_number, refund.share_percent, refund.share_usd) == (sale.payment_number,
                                                                                  sale.share_percent, -sale.share_usd)
        assert (refund.occurred_ts, refund.referral_record_id) == (int(refunded_at.timestamp()),
                                                                   sale.referral_record_id)

    async def test_a_refund_of_a_transaction_without_a_sale_is_nothing(self):
        user_id = uuid4()
        with partner_database() as database:
            entered_code(database, user_id, NOW - timedelta(days=1))
            await record(webhook(user_id, PartnerEventKind.REFUND, transaction_id="tx-other"))

        assert stored_sales(database) == []

    async def test_a_retried_refund_is_recorded_once(self):
        user_id = uuid4()
        with partner_database() as database:
            entered_code(database, user_id, NOW - timedelta(days=1))
            await record(webhook(user_id))
            await record(webhook(user_id, PartnerEventKind.REFUND))
            await record(webhook(user_id, PartnerEventKind.REFUND))

        assert [sale.kind for sale in stored_sales(database)] == [PartnerSaleKind.SALE, PartnerSaleKind.REFUND]
