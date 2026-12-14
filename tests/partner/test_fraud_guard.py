"""
Self-dealing: the partner's own account is never his customer, and /payouts points at sales that look like the
partner paid for them (first payments in a burst, one store purchase behind several accounts).
"""
from datetime import timedelta
from decimal import Decimal
from uuid import uuid4

import pytest

from model.partner import Partner, PartnerPayout, PartnerSale, PayoutFlag, PayoutStatus, payout_flags
from model.partner.review import BURST_WINDOW
from tests.partner.partners import (CAMPAIGN, NOW, WALLET, a_sale, account, entered_code, partner_database,
                                   stored_accounts, stored_sales, webhook)
from usecases.api.admin.partners.payouts import OpenPartnerPayoutsUseCase
from usecases.api.partner.models import OpenPayoutsRequest
from usecases.api.partner.record_sale import RecordPartnerSaleUseCase
from adapters.telegram.formatters.partner import PartnerFormatter

PARTNER_TELEGRAM_ID = 555001


def partner_bound(database) -> None:
    database[Partner.identity()].docs.append(Partner(campaign_id=CAMPAIGN, telegram_id=PARTNER_TELEGRAM_ID,
                                                     bound_at=NOW - timedelta(days=60)).serialize())


@pytest.mark.asyncio
class TestOwnAccount:

    async def test_the_partners_own_telegram_account_is_not_his_customer(self):
        with partner_database() as database:
            partner_bound(database)
            own = account(database, PARTNER_TELEGRAM_ID)
            entered_code(database, own.uuid, NOW - timedelta(days=1))
            response = await RecordPartnerSaleUseCase().execute(webhook(own.uuid))
            (decided,) = stored_accounts(database)
            assert not stored_sales(database)
        assert response.value.campaign_id is None
        assert (decided.user_id, decided.campaign_id) == (own.uuid, None)

    @pytest.mark.parametrize("telegram_id", [None, 555002])
    async def test_an_account_of_another_or_no_telegram_account_is(self, telegram_id):
        with partner_database() as database:
            partner_bound(database)
            follower = account(database, telegram_id)
            entered_code(database, follower.uuid, NOW - timedelta(days=1))
            response = await RecordPartnerSaleUseCase().execute(webhook(follower.uuid))
        assert response.value.campaign_id == CAMPAIGN

    async def test_a_campaign_without_a_partner_bound_counts_as_before(self):
        with partner_database() as database:
            follower = account(database, PARTNER_TELEGRAM_ID)
            entered_code(database, follower.uuid, NOW - timedelta(days=1))
            response = await RecordPartnerSaleUseCase().execute(webhook(follower.uuid))
        assert response.value.campaign_id == CAMPAIGN


class TestPayoutFlags:

    def test_first_payments_spread_over_days_are_not_flagged(self):
        sales = [a_sale(at=NOW + timedelta(days=day)) for day in range(4)]
        assert payout_flags(sales) == []

    def test_most_first_payments_within_a_day_are_a_burst(self):
        sales = [a_sale(at=NOW + timedelta(hours=hour)) for hour in (0, 3, 20)] + [a_sale(at=NOW + timedelta(days=9))]
        assert payout_flags(sales) == [PayoutFlag.FIRST_PAYMENTS_BURST]

    def test_half_within_a_day_is_not_a_burst(self):
        sales = [a_sale(at=NOW), a_sale(at=NOW + BURST_WINDOW), a_sale(at=NOW + timedelta(days=5)),
                 a_sale(at=NOW + timedelta(days=9))]
        assert payout_flags(sales) == []

    def test_two_customers_are_too_few_for_a_burst(self):
        assert payout_flags([a_sale(at=NOW), a_sale(at=NOW + timedelta(minutes=1))]) == []

    def test_renewals_do_not_make_a_burst(self):
        sales = [a_sale(at=NOW, payment_number=number) for number in (2, 3, 4)]
        assert payout_flags(sales) == []

    def test_one_store_purchase_behind_two_accounts_is_flagged(self):
        sales = [a_sale(at=NOW, original_transaction_id="apple-1"),
                 a_sale(at=NOW + timedelta(days=3), original_transaction_id="apple-1")]
        assert payout_flags(sales) == [PayoutFlag.SHARED_STORE_PURCHASE]

    def test_renewals_of_one_account_share_their_purchase_and_are_not_flagged(self):
        user_id = uuid4()
        sales = [a_sale(at=NOW + timedelta(days=30 * month), user_id=user_id, payment_number=month + 1,
                        original_transaction_id="apple-1") for month in range(3)]
        assert payout_flags(sales) == []


@pytest.mark.asyncio
async def test_open_requests_carry_the_flags_of_their_campaign():
    with partner_database() as database:
        for hour in (0, 1, 2):
            database[PartnerSale.identity()].docs.append(
                a_sale(at=NOW + timedelta(hours=hour)).serialize())
        request = PartnerPayout(campaign_id=CAMPAIGN, amount_usd=Decimal("20"), wallet=WALLET,
                                status=PayoutStatus.REQUESTED, requested_at=NOW, requested_ts=int(NOW.timestamp()))
        database[PartnerPayout.identity()].docs.append(request.serialize())
        value = (await OpenPartnerPayoutsUseCase().execute(OpenPayoutsRequest())).value
    (listed,) = value.payouts
    assert listed.flags == [PayoutFlag.FIRST_PAYMENTS_BURST]
    assert "CHECK first_payments_burst" in PartnerFormatter.open_payout(listed)
