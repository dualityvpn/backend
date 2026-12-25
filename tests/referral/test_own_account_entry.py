"""
A person's referral code entered from the referrer's own second account gives nobody anything: the same person is
two accounts that share a device or whose addresses name one person (``mailbox_owner``). Refused at the entry when
the accounts tell it then; else the entry is made invalid at the first connection (or at the first payment), gives
the account neither the premium trial nor the package, and its referrer's reward is refused.
"""
from unittest.mock import AsyncMock, patch
from uuid import uuid4

import pytest

from model.account.account import DevicePlatform, UserAccount, UserDevice, mailbox_owner
from model.referral import CodeType, ReferralCode, ReferralRecord, ReferralStatus
from model.referral.deferred_reward import DeferredRewardStatus
from model.traffic.package import PackageID
from tests.fakes.mongo import FakeDatabase
from tests.partner.partners import FakeAdaptyPeriods, an_account, partner_database, webhook
from tests.referral.test_referral_premium import a_friend, enter_code, stored_record, stored_rewards, stored_trials
from usecases.api.referral.exceptions import SelfReferralNotAllowed
from usecases.api.referral.referrer_reward import RewardReferrerUseCase
from usecases.api.referral.service import OWN_ACCOUNT_ENTRY_ALERT, ReferralService

DEVICE = "fcm-token-1"


def with_email(database: FakeDatabase, user: UserAccount, email: str) -> UserAccount:
    """The stored account ``user`` with the address ``email``."""
    user.email = email
    stored = next(doc for doc in database[UserAccount.identity()].docs if doc["uuid"] == str(user.uuid))
    stored["email"] = email
    return user


def a_user_code(database: FakeDatabase, referrer: UserAccount) -> ReferralCode:
    code = ReferralCode(code=uuid4().hex[:8].upper(), referrer_id=referrer.uuid, code_type=CodeType.USER_REFERRAL,
                        referrer_package_id=PackageID.SMALL, referred_package_id=PackageID.SMALL)
    database[ReferralCode.identity()].docs.append(code.serialize())
    return code


# One password hash for the accounts the predicate compares (bcrypt is slow on purpose).
ACCOUNT = UserAccount.new(email="template@example.org", plain_password="x" * 16, must_complete_challenge=False,
                          is_accepted_tos=True, is_accepted_privacy_policy=True)


def an_account_of(email: str, devices: tuple[str, ...] = ()) -> UserAccount:
    """An account (not stored) with the address ``email`` and the push tokens ``devices``."""
    return ACCOUNT.model_copy(update={
        "uuid": uuid4(), "email": email,
        "devices": [UserDevice(device_id=device, platform=DevicePlatform.GOOGLE) for device in devices],
    })


class TestMailboxOwner:

    @pytest.mark.parametrize("address, owner", [
        ("Sam.Lee@Example.org", "sam.lee"),
        ("sam.lee+promo@example.org", "sam.lee"),
        ("Sam.Lee+promo@gmail.com", "samlee"),
        ("s.a.m.lee@googlemail.com", "samlee"),
        (" samlee@example.net ", "samlee"),
    ])
    def test_is_the_local_part_lowercased_without_a_tag_and_gmail_dots(self, address, owner):
        assert mailbox_owner(address) == owner

    @pytest.mark.parametrize("address", [None, "", "tg42@telegram.invalid", "no-at-sign", "+tag@example.org"])
    def test_is_none_for_no_address_a_telegram_placeholder_or_no_local_part(self, address):
        assert mailbox_owner(address) is None


class TestSamePerson:

    @pytest.mark.parametrize("first, second", [
        ("sam.lee@example.org", "sam.lee@example.net"),  # one local part, two domains
        ("samlee+second@example.org", "SamLee@example.net"),
        ("sam.lee@gmail.com", "samlee@example.org"),
    ])
    def test_two_addresses_of_one_owner_are_one_person_whatever_the_domain(self, first, second):
        assert an_account_of(first).is_same_person_as(an_account_of(second))
        assert an_account_of(second).is_same_person_as(an_account_of(first))

    def test_a_shared_device_is_one_person(self):
        first = an_account_of("first@example.org", devices=("other", DEVICE))
        second = an_account_of("second@example.net", devices=(DEVICE,))
        assert first.is_same_person_as(second) and second.is_same_person_as(first)

    @pytest.mark.parametrize("first, second", [
        ("sam.lee@example.org", "samlee@example.net"),  # the dots count outside gmail.com
        ("first@example.org", "second@example.org"),
        ("tg1@telegram.invalid", "tg1@telegram.invalid"),  # a placeholder names nobody
    ])
    def test_other_owners_without_a_shared_device_are_two_people(self, first, second):
        assert not an_account_of(first, devices=("a",)).is_same_person_as(an_account_of(second, devices=("b",)))

    def test_accounts_without_devices_share_none(self):
        assert not an_account_of("first@example.org").is_same_person_as(an_account_of("second@example.org"))


@pytest.mark.asyncio
class TestTheCodeEntry:

    async def test_an_address_of_the_referrers_owner_is_refused_and_the_code_is_not_spent(self):
        service = ReferralService(register=FakeAdaptyPeriods())
        with partner_database() as database:
            referrer = with_email(database, an_account(database), "sam.lee@example.org")
            second = with_email(database, an_account(database), "Sam.Lee+2@example.net")
            code = a_user_code(database, referrer)

            with pytest.raises(SelfReferralNotAllowed):
                await service.validate_referral_code(code=code.code, referred_user_id=second.uuid)

        (stored,) = database[ReferralCode.identity()].docs
        assert stored["current_uses"] == 0
        assert database[ReferralRecord.identity()].docs == [] and stored_rewards(database) == []

    async def test_a_friend_is_let_through(self):
        service = ReferralService(register=FakeAdaptyPeriods())
        with partner_database() as database:
            referrer, friend = an_account(database), an_account(database)
            code = a_user_code(database, referrer)

            validated = await service.validate_referral_code(code=code.code, referred_user_id=friend.uuid)

        assert validated.uuid == code.uuid


@pytest.mark.asyncio
class TestTheFirstConnection:

    async def test_a_device_of_the_referrer_gives_nothing_and_refuses_the_referrers_reward(self):
        adapty = FakeAdaptyPeriods()
        service = ReferralService(register=adapty)
        with partner_database() as database, \
                patch.object(service, "grant_traffic_reward", AsyncMock()) as package, \
                patch("usecases.api.referral.service.alert", AsyncMock()) as alerted:
            referrer = an_account(database)
            second = an_account(database)
            record = await enter_code(database, referrer.uuid, second.uuid, service)
            # Both accounts report the same push token only after the entry.
            for user in (referrer, second):
                stored = next(doc for doc in database[UserAccount.identity()].docs if doc["uuid"] == str(user.uuid))
                stored["devices"] = [UserDevice(device_id=DEVICE, platform=DevicePlatform.GOOGLE).serialize()]

            await service.reward_first_connection(second.uuid)
            await service.reward_first_connection(second.uuid)
            paid = await RewardReferrerUseCase(register=adapty).execute(webhook(second.uuid))

        assert adapty.periods == [] and stored_trials(database) == []
        package.assert_not_awaited()
        entry = stored_record(database, record)
        assert entry.status == ReferralStatus.INVALID and entry.reward_granted_at is not None
        (reward,) = stored_rewards(database)
        assert reward.status == DeferredRewardStatus.REFUSED
        assert paid.value.reward_id is None
        alerted.assert_awaited_once()
        assert alerted.await_args.args[1] == OWN_ACCOUNT_ENTRY_ALERT
        assert set(alerted.await_args.kwargs) == {"record", "user"}

    async def test_a_friend_on_another_device_still_gets_the_trial(self):
        adapty = FakeAdaptyPeriods()
        service = ReferralService(register=adapty)
        with partner_database() as database, patch.object(service, "grant_traffic_reward", AsyncMock()):
            referrer = an_account(database, devices=("referrer-device",))
            friend = a_friend(database, devices=(DEVICE,))
            record = await enter_code(database, referrer.uuid, friend.uuid, service)

            await service.reward_first_connection(friend.uuid)

        assert [period.user_id for period in adapty.periods] == [friend.uuid]
        assert stored_record(database, record).status == ReferralStatus.PENDING


@pytest.mark.asyncio
class TestTheFirstPayment:

    async def test_the_referrers_own_account_paying_before_any_connection_earns_nothing(self):
        adapty = FakeAdaptyPeriods()
        service = ReferralService(register=adapty)
        with partner_database() as database, \
                patch.object(service, "grant_traffic_reward", AsyncMock()) as package, \
                patch("usecases.api.referral.service.alert", AsyncMock()):
            referrer = an_account(database, devices=(DEVICE,))
            second = an_account(database, devices=(DEVICE,))
            record = await enter_code(database, referrer.uuid, second.uuid, service)

            paid = await RewardReferrerUseCase(register=adapty).execute(webhook(second.uuid))
            await service.reward_first_connection(second.uuid)

        assert paid.value.status == DeferredRewardStatus.REFUSED
        assert adapty.periods == [] and stored_trials(database) == []
        package.assert_not_awaited()
        assert stored_record(database, record).status == ReferralStatus.INVALID
        assert [reward.status for reward in stored_rewards(database)] == [DeferredRewardStatus.REFUSED]
