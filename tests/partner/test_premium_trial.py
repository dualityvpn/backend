"""
The follower's premium trial: a partner's code gives the account that enters it the catalogue's
``partners.followerPremiumTrial`` (30 days of premium_monthly in the example catalogue), once per account and device,
registered with Adapty like a voucher redemption; never as a sale, a partner's share or a referrer's reward.
"""
import asyncio
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from unittest.mock import AsyncMock, patch
from uuid import uuid4

import pytest
from duality_config.catalog import InstalledConfig, Store

from model.account.account import DevicePlatform, ProfileTier, UserDevice, UserPaymentTier
from model.partner import (FollowerPremiumTrial, Partner, is_premium_trial_transaction, premium_trial_transaction_id,
                           usd)
from model.traffic.package import PackageID
from sdk.usecase import ApplicationError
from tests.partner.partners import (CAMPAIGN, NOT_A_PARTNER, NOW, account, partner_database, partner_terms,
                                   webhook)
from usecases.api.partner.base import BasePartnerUseCase
from usecases.api.partner.premium_trial import (GivePremiumTrialRequest, GivePremiumTrialUseCase,
                                                PremiumTrialRefusal, given_premium_trial_of)
from usecases.api.partner.record_sale import RecordPartnerSaleUseCase
from usecases.api.referral.service import PREMIUM_TRIAL_NOT_GIVEN_ALERT, ReferralService
from usecases.api.subscription.adapty_purchase import CustomStorePeriod, recorded_purchase
from usecases.api.voucher.grant import redeemed_voucher_of

TRIAL = InstalledConfig.partners().follower_premium_trial
DEVICE = "fcm-token-1"


class FakeAdaptyPeriods:
    """register_custom_store_period: the periods it was given, answering their end (or ``answer``)."""

    def __init__(self, answer: datetime | None = None, error: Exception | None = None):
        self.periods: list[CustomStorePeriod] = []
        self.answer = answer
        self.error = error

    async def __call__(self, period: CustomStorePeriod) -> datetime:
        await asyncio.sleep(0)
        self.periods.append(period)
        if self.error is not None:
            raise self.error
        return self.answer or period.ends_at


def an_account(database, tier: UserPaymentTier | None = None, devices: tuple[str, ...] = ()):
    user = account(database)
    if tier is not None or devices:
        stored = database["users"].docs[-1]
        user.tier = tier or user.tier
        user.devices = [UserDevice(device_id=device, platform=DevicePlatform.GOOGLE) for device in devices]
        stored.update(user.serialize())
    return user


async def give(user_id, adapty: FakeAdaptyPeriods, campaign_id: str = CAMPAIGN):
    response = await GivePremiumTrialUseCase(register=adapty).execute(
        GivePremiumTrialRequest(user_id=user_id, campaign_id=campaign_id))
    return response


def stored_trials(database) -> list[FollowerPremiumTrial]:
    return [FollowerPremiumTrial.model_validate(doc) for doc in database[FollowerPremiumTrial.identity()].docs]


@pytest.mark.asyncio
class TestGive:
    async def test_a_free_account_gets_the_catalogues_period_as_a_free_voucher_store_transaction(self):
        adapty = FakeAdaptyPeriods()
        with partner_database() as database:
            user = an_account(database, devices=(DEVICE,))
            before = datetime.now(UTC)

            response = await give(user.uuid, adapty)

        assert not response.has_errors() and response.value.refusal is None
        (period,) = adapty.periods
        product = InstalledConfig.catalog().get_voucher_product(TRIAL.product_id)
        assert product.access_level == "premium"
        assert period.store == Store.VOUCHER
        assert period.user_id == user.uuid
        assert period.product.custom_store_product_id == product.custom_store_product_id
        assert period.transaction_id == premium_trial_transaction_id(user.uuid)
        assert (period.price_value, period.price_currency) == (TRIAL.reported_price, TRIAL.reported_currency) \
               == (0.0, "USD")
        assert period.ends_at - period.starts_at == timedelta(days=TRIAL.days) == timedelta(days=30)
        assert period.starts_at >= before
        assert response.value.access_until == period.ends_at
        (trial,) = stored_trials(database)
        assert (trial.user_id, trial.campaign_id, trial.device_ids) == (user.uuid, CAMPAIGN, [DEVICE])
        assert trial.access_until == period.ends_at

    async def test_an_account_gets_it_once_ever_whichever_partners_code(self):
        adapty = FakeAdaptyPeriods()
        with partner_database() as database:
            user = an_account(database)
            await give(user.uuid, adapty)

            again = await give(user.uuid, adapty, campaign_id=InstalledConfig.partners().campaign_prefix + "boris")

        assert again.value.refusal == PremiumTrialRefusal.ACCOUNT_HAD_ONE and again.value.access_until is None
        assert len(adapty.periods) == 1 and len(stored_trials(database)) == 1

    async def test_two_entries_at_once_give_one_period(self):
        adapty = FakeAdaptyPeriods()
        with partner_database(indexed=True) as database:
            user = an_account(database)

            answers = await asyncio.gather(give(user.uuid, adapty), give(user.uuid, adapty))

        assert sorted(answer.value.refusal is None for answer in answers) == [False, True]
        assert len(adapty.periods) == 1 and len(stored_trials(database)) == 1

    async def test_another_account_on_a_device_that_had_one_gets_none(self):
        adapty = FakeAdaptyPeriods()
        with partner_database() as database:
            first = an_account(database, devices=(DEVICE,))
            second = an_account(database, devices=("other-device", DEVICE))
            await give(first.uuid, adapty)

            refused = await give(second.uuid, adapty)

        assert refused.value.refusal == PremiumTrialRefusal.DEVICE_HAD_ONE
        assert len(adapty.periods) == 1

    async def test_accounts_without_devices_are_not_taken_for_one_device(self):
        adapty = FakeAdaptyPeriods()
        with partner_database() as database:
            first, second = an_account(database), an_account(database)
            await give(first.uuid, adapty)

            response = await give(second.uuid, adapty)

        assert response.value.refusal is None and len(adapty.periods) == 2

    @pytest.mark.parametrize("tier", [
        UserPaymentTier(tier=ProfileTier.SUBSCRIPTION, active_until=datetime.now(UTC) + timedelta(days=5),
                        access_level_id="basic"),
        UserPaymentTier(tier=ProfileTier.LIFETIME),
    ])
    async def test_an_account_with_a_running_subscription_or_lifetime_gets_none(self, tier):
        adapty = FakeAdaptyPeriods()
        with partner_database() as database:
            user = an_account(database, tier=tier)

            response = await give(user.uuid, adapty)

        assert response.value.refusal == PremiumTrialRefusal.SUBSCRIBED
        assert adapty.periods == [] and stored_trials(database) == []

    async def test_a_lapsed_subscriber_gets_it(self):
        adapty = FakeAdaptyPeriods()
        lapsed = UserPaymentTier(tier=ProfileTier.SUBSCRIPTION, active_until=datetime.now(UTC) - timedelta(days=1))
        with partner_database() as database:
            user = an_account(database, tier=lapsed)

            response = await give(user.uuid, adapty)

        assert response.value.refusal is None

    async def test_the_partners_own_account_gets_none(self):
        adapty = FakeAdaptyPeriods()
        with partner_database() as database:
            user = an_account(database)
            database[Partner.identity()].docs.append(
                Partner(campaign_id=CAMPAIGN, user_id=user.uuid, bound_at=NOW).serialize())

            response = await give(user.uuid, adapty)

        assert response.value.refusal == PremiumTrialRefusal.OWN_CODE and adapty.periods == []

    async def test_a_code_of_no_partner_or_a_catalogue_without_the_trial_gives_none(self):
        adapty = FakeAdaptyPeriods()
        with partner_database() as database:
            user = an_account(database)
            not_partner = await give(user.uuid, adapty, campaign_id=NOT_A_PARTNER)
            with partner_terms(follower_premium_trial=None):
                not_in_catalogue = await give(user.uuid, adapty)

        assert not_partner.value.refusal == PremiumTrialRefusal.NOT_A_PARTNER
        assert not_in_catalogue.value.refusal == PremiumTrialRefusal.NONE_IN_CATALOGUE
        assert adapty.periods == []

    async def test_adapty_refusing_is_an_error_and_the_account_may_get_it_later(self):
        refusing = FakeAdaptyPeriods(error=ApplicationError(status=400, message="refused", error_source="adapty"))
        with partner_database() as database:
            user = an_account(database)

            failed = await give(user.uuid, refusing)
            later = await give(user.uuid, FakeAdaptyPeriods())

        assert failed.has_errors()
        assert later.value.refusal is None and len(stored_trials(database)) == 1

    async def test_the_end_adapty_reports_is_the_one_kept(self):
        reported = datetime.now(UTC) + timedelta(days=31)
        with partner_database() as database:
            user = an_account(database)

            response = await give(user.uuid, FakeAdaptyPeriods(answer=reported))

        assert response.value.access_until == reported
        assert stored_trials(database)[0].access_until == reported


@pytest.mark.asyncio
class TestTheCodeEntry:
    """ReferralService.distribute_rewards: the premium trial in place of the code's package, the package without it."""

    async def test_a_partners_code_gives_the_trial_and_not_the_package(self):
        until = datetime.now(UTC) + timedelta(days=30)
        service = ReferralService()
        with patch.object(service, "give_premium_trial", AsyncMock(return_value=until)) as trial, \
                patch.object(service, "grant_traffic_reward", AsyncMock()) as package:
            answer = await service.distribute_rewards(uuid4(), uuid4(), PackageID.SMALL, campaign_id=CAMPAIGN)

        assert answer == until
        trial.assert_awaited_once()
        package.assert_not_awaited()

    async def test_without_the_trial_the_code_gives_its_package(self):
        service = ReferralService()
        user_id = uuid4()
        with patch.object(service, "give_premium_trial", AsyncMock(return_value=None)), \
                patch.object(service, "grant_traffic_reward", AsyncMock()) as package:
            answer = await service.distribute_rewards(user_id, uuid4(), PackageID.SMALL, campaign_id=CAMPAIGN)

        assert answer is None
        package.assert_awaited_once_with(user_id, PackageID.SMALL)

    async def test_a_code_of_no_campaign_never_asks_for_the_trial(self):
        service = ReferralService()
        with patch.object(service, "give_premium_trial", AsyncMock()) as trial, \
                patch.object(service, "grant_traffic_reward", AsyncMock()) as package:
            await service.distribute_rewards(uuid4(), uuid4(), PackageID.SMALL, PackageID.SMALL)

        trial.assert_not_awaited()
        assert package.await_count == 2

    async def test_a_failed_trial_is_alerted_and_gives_none(self):
        failing = AsyncMock()
        failing.return_value.execute = AsyncMock(return_value=type("Failed", (), {
            "has_errors": lambda self: True, "get_error": lambda self: ApplicationError(status=400, message="x")})())
        with patch("usecases.api.referral.service.GivePremiumTrialUseCase", new=lambda: failing.return_value), \
                patch("usecases.api.referral.service.alert", AsyncMock()) as alerted:
            answer = await ReferralService().give_premium_trial(uuid4(), CAMPAIGN)

        assert answer is None
        assert alerted.await_args.args[1] == PREMIUM_TRIAL_NOT_GIVEN_ALERT


@pytest.mark.asyncio
class TestTheWebhook:
    """Adapty's events of a premium trial: its tier is ours to end, and it is nobody's sale or revenue."""

    async def test_the_trial_is_a_recorded_purchase_of_the_voucher_store(self):
        with partner_database() as database:
            user = an_account(database)
            await give(user.uuid, FakeAdaptyPeriods())
            transaction_id = premium_trial_transaction_id(user.uuid)
            with patch("usecases.api.voucher.grant.BaseVoucherUseCase.find_redeemed", AsyncMock(return_value=None)):
                recorded = await recorded_purchase(Store.VOUCHER.value, transaction_id)

        assert recorded is not None and recorded.access_level_id == "premium"
        assert recorded.access_until == stored_trials(database)[0].access_until

    async def test_a_trial_id_is_no_voucher_id_and_a_voucher_id_no_trial_id(self):
        transaction_id = premium_trial_transaction_id(uuid4())
        assert len(transaction_id) <= 50
        assert is_premium_trial_transaction(transaction_id)
        assert not is_premium_trial_transaction(uuid4().hex)
        assert await redeemed_voucher_of(transaction_id) is None
        assert await given_premium_trial_of(uuid4().hex) is None

    async def test_its_event_is_no_partner_sale(self):
        with partner_database() as database:
            user = an_account(database)
            request = webhook(user.uuid, store=Store.VOUCHER.value,
                              transaction_id=premium_trial_transaction_id(user.uuid))

            response = await RecordPartnerSaleUseCase().execute(request)

        assert response.value.campaign_id is None and response.value.entry_id is None
        assert database.adapty.reads == 0

    async def test_its_reported_price_is_unpaid_revenue(self):
        with partner_database() as database, partner_terms(
                follower_premium_trial=TRIAL.__class__(product_id=TRIAL.product_id, days=TRIAL.days,
                                                       reported_price=0.01, reported_currency="USD")):
            user = an_account(database)
            before = await BasePartnerUseCase.unpaid_revenue_usd(user.uuid)
            await give(user.uuid, FakeAdaptyPeriods())
            after = await BasePartnerUseCase.unpaid_revenue_usd(user.uuid)

        assert (before, after) == (Decimal(0), usd(0.01))
