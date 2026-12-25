"""
A person's referral code gives premium (the catalogue's ``referral`` premium): the account that enters it gets
``referredPremiumDays`` at its first VPN connection, once per account and device, and the referrer
``referrerPremiumDays`` when that account first pays, at most ``referrerRewardsPerYear`` times a calendar year.
Nothing is given at the code entry.
"""
import asyncio
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, patch
from uuid import UUID, uuid4

import pytest
from duality_config.catalog import InstalledConfig, Store

from model.account.account import ProfileTier, UserAccount, UserPaymentTier
from model.partner import FollowerPremiumTrial, premium_trial_transaction_id
from model.referral import CodeType, ReferralCode, ReferralRecord, ReferralStatus
from model.referral.deferred_reward import (DeferredReferrerReward, DeferredRewardStatus,
                                            is_referrer_reward_transaction, referrer_reward_transaction_id)
from model.traffic.package import PackageID
from sdk.usecase import ApplicationError
from tests.fakes.mongo import FakeDatabase
from tests.partner.partners import (CAMPAIGN, FakeAdaptyPeriods, an_account, partner_database, referral_premium,
                                   webhook)
from usecases.api.partner.base import BasePartnerUseCase
from usecases.api.partner.premium_trial import GivePremiumTrialRequest, GivePremiumTrialUseCase, PremiumTrialRefusal
from usecases.api.partner.models import PartnerEventKind
from usecases.api.referral.exceptions import RewardUnavailableWhileSubscribed
from usecases.api.referral.referrer_reward import RewardReferrerUseCase
from usecases.api.referral.service import PACKAGE_INSTEAD_OF_TRIAL, ReferralService
from usecases.api.subscription.adapty_purchase import recorded_purchase

PREMIUM = InstalledConfig.referral().premium
TRIAL = InstalledConfig.partners().follower_premium_trial
DEVICE = "fcm-token-1"
# The moment the catalogue's referral premium starts (``referredJoinedFrom``); an account that signed up then gets it.
JOINED_FROM = PREMIUM.referred_joined_from or datetime.now(UTC)
SUBSCRIBED = UserPaymentTier(tier=ProfileTier.SUBSCRIPTION, active_until=datetime.now(UTC) + timedelta(days=5),
                             access_level_id="basic")


async def enter_code(database: FakeDatabase, referrer_id: UUID, friend_id: UUID,
                     service: ReferralService) -> ReferralRecord:
    """The friend enters a code of the referrer, as ApplyReferralCodeUseCase does after validating it."""
    code = ReferralCode(code=uuid4().hex[:8].upper(), referrer_id=referrer_id, code_type=CodeType.USER_REFERRAL,
                        referrer_package_id=PackageID.SMALL, referred_package_id=PackageID.SMALL)
    database[ReferralCode.identity()].docs.append(code.serialize())
    record = await service.process_referral(code, friend_id)
    await service.reward_code_entry(code, record)
    return record


def a_friend(database: FakeDatabase, **changes) -> UserAccount:
    """An account that signed up when the referral premium had started (``referredJoinedFrom``)."""
    return an_account(database, joined_on=JOINED_FROM, **changes)


def stored_rewards(database: FakeDatabase) -> list[DeferredReferrerReward]:
    return [DeferredReferrerReward.model_validate(doc) for doc in database[DeferredReferrerReward.identity()].docs]


def stored_trials(database: FakeDatabase) -> list[FollowerPremiumTrial]:
    return [FollowerPremiumTrial.model_validate(doc) for doc in database[FollowerPremiumTrial.identity()].docs]


def stored_record(database: FakeDatabase, record: ReferralRecord) -> ReferralRecord:
    return next(ReferralRecord.model_validate(doc) for doc in database[ReferralRecord.identity()].docs
                if doc["uuid"] == str(record.uuid))


def test_the_example_catalogue_gives_a_month_twelve_times_a_year():
    assert (PREMIUM.referred_premium_days, PREMIUM.referrer_premium_days, PREMIUM.referrer_rewards_per_year) \
           == (30, 30, 12)


@pytest.mark.asyncio
class TestTheCodeEntry:

    async def test_gives_nothing_and_stores_the_referrers_reward_awaiting_a_payment(self):
        adapty = FakeAdaptyPeriods()
        service = ReferralService(register=adapty)
        with partner_database() as database, \
                patch.object(service, "grant_traffic_reward", AsyncMock()) as package:
            referrer, friend = an_account(database), an_account(database, devices=(DEVICE,))
            record = await enter_code(database, referrer.uuid, friend.uuid, service)

        assert adapty.periods == [] and stored_trials(database) == []
        package.assert_not_awaited()
        (reward,) = stored_rewards(database)
        assert reward.status == DeferredRewardStatus.AWAITING_PAYMENT
        assert (reward.referrer_id, reward.referred_id, reward.referral_record_id) == (referrer.uuid, friend.uuid,
                                                                                        record.uuid)
        assert reward.premium_days == PREMIUM.referrer_premium_days
        assert stored_record(database, record).reward_granted_at is None


@pytest.mark.asyncio
class TestTheFirstConnection:

    async def test_the_friend_gets_the_trial_once(self):
        adapty = FakeAdaptyPeriods()
        service = ReferralService(register=adapty)
        with partner_database() as database, \
                patch.object(service, "grant_traffic_reward", AsyncMock()) as package:
            referrer, friend = an_account(database), a_friend(database, devices=(DEVICE,))
            record = await enter_code(database, referrer.uuid, friend.uuid, service)

            await service.reward_first_connection(friend.uuid)
            await service.reward_first_connection(friend.uuid)

        (period,) = adapty.periods
        assert period.store == Store.VOUCHER and period.user_id == friend.uuid
        assert period.transaction_id == premium_trial_transaction_id(friend.uuid)
        assert period.product.config_product_id == TRIAL.product_id
        assert period.ends_at - period.starts_at == timedelta(days=PREMIUM.referred_premium_days)
        assert (period.price_value, period.price_currency) == (TRIAL.reported_price, TRIAL.reported_currency)
        (trial,) = stored_trials(database)
        assert (trial.user_id, trial.campaign_id, trial.device_ids) == (friend.uuid, None, [DEVICE])
        assert stored_record(database, record).reward_granted_at is not None
        package.assert_not_awaited()

    async def test_an_account_that_entered_no_code_gets_nothing(self):
        adapty = FakeAdaptyPeriods()
        with partner_database() as database:
            user = an_account(database)
            await ReferralService(register=adapty).reward_first_connection(user.uuid)

        assert adapty.periods == [] and stored_trials(database) == []

    async def test_a_second_account_on_the_device_gets_neither_the_trial_nor_the_package(self):
        adapty = FakeAdaptyPeriods()
        service = ReferralService(register=adapty)
        with partner_database() as database, \
                patch.object(service, "grant_traffic_reward", AsyncMock()) as package:
            referrer = an_account(database)
            first = a_friend(database, devices=(DEVICE,))
            second = a_friend(database, devices=("other-device", DEVICE))
            await enter_code(database, referrer.uuid, first.uuid, service)
            second_entry = await enter_code(database, referrer.uuid, second.uuid, service)

            await service.reward_first_connection(first.uuid)
            await service.reward_first_connection(second.uuid)

        assert [period.user_id for period in adapty.periods] == [first.uuid]
        package.assert_not_awaited()
        assert stored_record(database, second_entry).reward_granted_at is not None

    async def test_of_two_accounts_on_one_device_at_once_one_gets_it(self):
        adapty = FakeAdaptyPeriods()
        service = ReferralService(register=adapty)
        looked_up = BasePartnerUseCase.find_premium_trial_on_devices

        async def both_look_first(device_ids):
            # Both connections find the device without a trial before either claims one.
            found = await looked_up(device_ids)
            await asyncio.sleep(0)
            return found

        with partner_database(indexed=True) as database, \
                patch.object(service, "grant_traffic_reward", AsyncMock()), \
                patch.object(BasePartnerUseCase, "find_premium_trial_on_devices", staticmethod(both_look_first)):
            referrer = an_account(database)
            first, second = a_friend(database, devices=(DEVICE,)), a_friend(database, devices=(DEVICE,))
            await enter_code(database, referrer.uuid, first.uuid, service)
            await enter_code(database, referrer.uuid, second.uuid, service)

            await asyncio.gather(service.reward_first_connection(first.uuid),
                                 service.reward_first_connection(second.uuid))

        assert len(stored_trials(database)) == 1

    async def test_a_partner_trial_on_the_device_refuses_the_referral_one(self):
        adapty = FakeAdaptyPeriods()
        service = ReferralService(register=adapty)
        with partner_database() as database, \
                patch.object(service, "grant_traffic_reward", AsyncMock()):
            referrer, friend = an_account(database), a_friend(database, devices=(DEVICE,))
            given = FollowerPremiumTrial(user_id=uuid4(), campaign_id="creator_anna", product_id=TRIAL.product_id,
                                         transaction_id=premium_trial_transaction_id(uuid4()), device_ids=[DEVICE],
                                         granted_at=datetime.now(UTC), access_until=datetime.now(UTC))
            database[FollowerPremiumTrial.identity()].docs.append(given.serialize())
            await enter_code(database, referrer.uuid, friend.uuid, service)

            await service.reward_first_connection(friend.uuid)

        assert adapty.periods == []

    async def test_a_subscribed_friend_gets_the_codes_package_instead(self):
        adapty = FakeAdaptyPeriods()
        service = ReferralService(register=adapty)
        with partner_database() as database, \
                patch.object(service, "grant_traffic_reward", AsyncMock()) as package:
            referrer, friend = an_account(database), an_account(database, tier=SUBSCRIBED)
            await enter_code(database, referrer.uuid, friend.uuid, service)

            await service.reward_first_connection(friend.uuid)

        assert adapty.periods == []
        package.assert_awaited_once_with(friend.uuid, PackageID.SMALL)

    async def test_a_trial_adapty_refused_waits_for_the_next_connection(self):
        failing = FakeAdaptyPeriods(error=ApplicationError(status=503, message="adapty down"))
        service = ReferralService(register=failing)
        with partner_database() as database, \
                patch("usecases.api.referral.service.alert", AsyncMock()) as alerted:
            referrer, friend = an_account(database), a_friend(database, devices=(DEVICE,))
            record = await enter_code(database, referrer.uuid, friend.uuid, service)

            await service.reward_first_connection(friend.uuid)
            assert stored_record(database, record).reward_granted_at is None and stored_trials(database) == []
            service.register = FakeAdaptyPeriods()
            await service.reward_first_connection(friend.uuid)

        alerted.assert_awaited_once()
        assert len(stored_trials(database)) == 1

    async def test_a_failing_reward_is_alerted_never_raised_and_waits_for_the_next_connection(self):
        service = ReferralService(register=FakeAdaptyPeriods())
        with partner_database() as database, \
                patch("usecases.api.referral.service.alert", AsyncMock()) as alerted:
            referrer, friend = an_account(database), a_friend(database, devices=(DEVICE,))
            record = await enter_code(database, referrer.uuid, friend.uuid, service)
            with patch("usecases.api.referral.service.GivePremiumTrialUseCase.execute",
                       AsyncMock(side_effect=RuntimeError("database down"))):
                await service.reward_first_connection(friend.uuid)
            assert stored_record(database, record).reward_granted_at is None and stored_trials(database) == []
            await service.reward_first_connection(friend.uuid)

        alerted.assert_awaited_once()
        assert len(stored_trials(database)) == 1


@pytest.mark.asyncio
class TestTheSignupDate:
    """The friend gets the trial only when it signed up at or after ``referredJoinedFrom``; earlier, the package."""

    STARTS = datetime(2027, 1, 1, tzinfo=UTC)

    async def connect(self, joined_on: datetime, joined_from: datetime | None = STARTS):
        adapty = FakeAdaptyPeriods()
        service = ReferralService(register=adapty)
        with partner_database() as database, referral_premium(referred_joined_from=joined_from), \
                patch.object(service, "grant_traffic_reward", AsyncMock()) as package:
            referrer = an_account(database)
            friend = an_account(database, devices=(DEVICE,), joined_on=joined_on)
            record = await enter_code(database, referrer.uuid, friend.uuid, service)
            await service.reward_first_connection(friend.uuid)
        return adapty, package, record, database

    @pytest.mark.parametrize("joined_on", [STARTS, STARTS + timedelta(seconds=1), STARTS + timedelta(days=40)])
    async def test_an_account_that_signed_up_from_the_date_gets_the_trial(self, joined_on):
        adapty, package, _, database = await self.connect(joined_on)

        (period,) = adapty.periods
        assert period.ends_at - period.starts_at == timedelta(days=PREMIUM.referred_premium_days)
        assert len(stored_trials(database)) == 1
        package.assert_not_awaited()

    @pytest.mark.parametrize("joined_on", [STARTS - timedelta(seconds=1), datetime(2026, 12, 31, 23, 59),
                                           datetime(2025, 6, 1, tzinfo=UTC)])
    async def test_an_account_that_signed_up_earlier_gets_the_codes_package(self, joined_on):
        adapty, package, record, database = await self.connect(joined_on)

        assert adapty.periods == [] and stored_trials(database) == []
        package.assert_awaited_once_with(record.referred_id, record.referred_package_id)
        assert stored_record(database, record).reward_granted_at is not None

    async def test_without_a_date_any_account_gets_the_trial(self):
        adapty, package, _, database = await self.connect(datetime(2025, 6, 1, tzinfo=UTC), joined_from=None)

        assert len(adapty.periods) == 1 and len(stored_trials(database)) == 1
        package.assert_not_awaited()

    async def test_the_refusal_is_joined_before_and_a_partners_code_ignores_the_date(self):
        with partner_database() as database, referral_premium(referred_joined_from=self.STARTS):
            old = an_account(database, joined_on=datetime(2025, 6, 1, tzinfo=UTC))
            referral = await GivePremiumTrialUseCase(register=FakeAdaptyPeriods()).execute(
                GivePremiumTrialRequest(user_id=old.uuid))
            partner = await GivePremiumTrialUseCase(register=FakeAdaptyPeriods()).execute(
                GivePremiumTrialRequest(user_id=old.uuid, campaign_id=CAMPAIGN))

        assert referral.value.refusal == PremiumTrialRefusal.JOINED_BEFORE
        assert PremiumTrialRefusal.JOINED_BEFORE in PACKAGE_INSTEAD_OF_TRIAL
        assert partner.value.refusal is None and partner.value.access_until is not None


@pytest.mark.asyncio
class TestTheReferrersReward:

    async def friend_of(self, database, service, referrer_tier: UserPaymentTier | None = None):
        referrer, friend = an_account(database, tier=referrer_tier), an_account(database)
        record = await enter_code(database, referrer.uuid, friend.uuid, service)
        return referrer, friend, record

    async def test_the_friends_first_payment_gives_the_referrer_a_month(self):
        adapty = FakeAdaptyPeriods()
        service = ReferralService(register=adapty)
        with partner_database() as database:
            referrer, friend, record = await self.friend_of(database, service)

            response = await RewardReferrerUseCase(register=adapty).execute(webhook(friend.uuid))

        (reward,) = stored_rewards(database)
        assert response.value.reward_id == reward.uuid and response.value.status == DeferredRewardStatus.CLAIMED
        (period,) = adapty.periods
        assert period.user_id == referrer.uuid and period.store == Store.VOUCHER
        assert period.transaction_id == referrer_reward_transaction_id(reward.uuid)
        assert period.ends_at - period.starts_at == timedelta(days=PREMIUM.referrer_premium_days)
        assert reward.status == DeferredRewardStatus.CLAIMED and reward.transaction_id == period.transaction_id
        assert reward.earned_year == webhook(friend.uuid).occurred_at.year
        assert stored_record(database, record).status == ReferralStatus.COMPLETED

    async def test_a_renewal_and_a_later_purchase_give_nothing_more(self):
        adapty = FakeAdaptyPeriods()
        service = ReferralService(register=adapty)
        with partner_database() as database:
            _, friend, _ = await self.friend_of(database, service)
            reward_referrer = RewardReferrerUseCase(register=adapty)

            renewal = await reward_referrer.execute(webhook(friend.uuid, kind=PartnerEventKind.RENEWAL))
            assert renewal.value.reward_id is None
            assert stored_rewards(database)[0].status == DeferredRewardStatus.AWAITING_PAYMENT

            await reward_referrer.execute(webhook(friend.uuid))
            await reward_referrer.execute(webhook(friend.uuid))
            await reward_referrer.execute(webhook(friend.uuid, kind=PartnerEventKind.RENEWAL, transaction_id="tx-2"))

        assert len(adapty.periods) == 1

    @pytest.mark.parametrize("change", [
        {"store": Store.VOUCHER.value},  # a free period (a voucher, a premium trial) is no payment
        {"production": False},  # a sandbox purchase is nobody's money
    ])
    async def test_a_free_or_sandbox_purchase_earns_nothing(self, change):
        adapty = FakeAdaptyPeriods()
        service = ReferralService(register=adapty)
        with partner_database() as database:
            _, friend, _ = await self.friend_of(database, service)

            await RewardReferrerUseCase(register=adapty).execute(webhook(friend.uuid, **change))

        assert adapty.periods == []
        assert stored_rewards(database)[0].status == DeferredRewardStatus.AWAITING_PAYMENT

    async def test_a_friend_who_had_paid_before_the_code_earns_nothing(self):
        adapty = FakeAdaptyPeriods()
        service = ReferralService(register=adapty)
        with partner_database() as database:
            _, friend, _ = await self.friend_of(database, service)
            purchase = webhook(friend.uuid)
            database.adapty.total_revenue_usd = purchase.revenue.price_usd * 2

            response = await RewardReferrerUseCase(register=adapty).execute(purchase)

        assert response.value.status == DeferredRewardStatus.EXPIRED and adapty.periods == []

    async def test_at_most_the_yearly_cap_is_earned_in_a_calendar_year(self):
        adapty = FakeAdaptyPeriods()
        service = ReferralService(register=adapty)
        with partner_database() as database:
            referrer, friend, _ = await self.friend_of(database, service)
            purchase = webhook(friend.uuid)
            for year in (purchase.occurred_at.year, purchase.occurred_at.year - 1):
                for _ in range(PREMIUM.referrer_rewards_per_year):
                    earned = DeferredReferrerReward(referrer_id=referrer.uuid, referred_id=uuid4(),
                                                    reward_package_id="x", premium_days=30, earned_year=year,
                                                    status=DeferredRewardStatus.CLAIMED)
                    database[DeferredReferrerReward.identity()].docs.append(earned.serialize())

            capped = await RewardReferrerUseCase(register=adapty).execute(purchase)
            next_year = webhook(friend.uuid, at=purchase.occurred_at.replace(year=purchase.occurred_at.year + 1))
            later_friend = an_account(database)
            await enter_code(database, referrer.uuid, later_friend.uuid, service)
            earned_next_year = await RewardReferrerUseCase(register=adapty).execute(
                next_year.model_copy(update={"user_id": later_friend.uuid}))

        assert capped.value.status == DeferredRewardStatus.EXPIRED
        assert earned_next_year.value.status == DeferredRewardStatus.CLAIMED
        assert [period.user_id for period in adapty.periods] == [referrer.uuid]

    async def test_a_subscribed_referrer_keeps_it_pending_and_claims_it_when_the_subscription_ends(self):
        adapty = FakeAdaptyPeriods()
        service = ReferralService(register=adapty)
        with partner_database() as database:
            referrer, friend, _ = await self.friend_of(database, service, referrer_tier=SUBSCRIBED)

            response = await RewardReferrerUseCase(register=adapty).execute(webhook(friend.uuid))
            assert response.value.status == DeferredRewardStatus.PENDING and adapty.periods == []
            with pytest.raises(RewardUnavailableWhileSubscribed):
                await service.claim_single_deferred_reward(response.value.reward_id, referrer.uuid)

            stored = next(doc for doc in database["users"].docs if doc["uuid"] == str(referrer.uuid))
            stored["tier"] = UserPaymentTier().model_dump(mode="json")
            claimed = await service.claim_single_deferred_reward(response.value.reward_id, referrer.uuid)

        assert claimed.status == DeferredRewardStatus.CLAIMED and claimed.access_until == adapty.periods[0].ends_at
        assert adapty.periods[0].user_id == referrer.uuid

    async def test_a_month_adapty_refused_stays_pending(self):
        failing = FakeAdaptyPeriods(error=ApplicationError(status=503, message="adapty down"))
        service = ReferralService(register=failing)
        with partner_database() as database:
            _, friend, _ = await self.friend_of(database, service)

            response = await RewardReferrerUseCase(register=failing).execute(webhook(friend.uuid))

        assert response.has_errors()
        (reward,) = stored_rewards(database)
        assert reward.status == DeferredRewardStatus.PENDING and reward.transaction_id is None

    async def test_the_month_is_a_recorded_purchase_of_the_voucher_store(self):
        adapty = FakeAdaptyPeriods()
        service = ReferralService(register=adapty)
        with partner_database() as database:
            _, friend, _ = await self.friend_of(database, service)
            await RewardReferrerUseCase(register=adapty).execute(webhook(friend.uuid))
            (reward,) = stored_rewards(database)
            with patch("usecases.api.voucher.grant.BaseVoucherUseCase.find_redeemed", AsyncMock(return_value=None)):
                recorded = await recorded_purchase(Store.VOUCHER.value, reward.transaction_id)

        assert is_referrer_reward_transaction(reward.transaction_id) and len(reward.transaction_id) <= 50
        assert recorded is not None and recorded.access_until == reward.access_until
        assert recorded.access_level_id == InstalledConfig.catalog().get_voucher_product(TRIAL.product_id).access_level
