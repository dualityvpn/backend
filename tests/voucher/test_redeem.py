"""Redeeming a voucher key: once, by one account, and the key stays usable when the subscription is not given."""
import asyncio
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest
from duality_config.catalog import Store

from model.account.account import ProfileTier
from model.voucher import VoucherKey, VoucherStatus, displayed_voucher_key, new_voucher_key
from sdk.usecase import ApplicationError
from tests.fakes.catalog import BASIC_MONTH, BASIC_YEAR, PREMIUM_YEAR, Catalogue, SMALL_PACKAGE
from tests.voucher.vouchers import (
    ADAPTY_DOWN, RecordingGrant, a_voucher, stored_account, stored_key, voucher_database,
)
from usecases.api.voucher.exceptions import (
    VoucherAccountSubscribed, VoucherKeyAlreadyRedeemed, VoucherKeyNotFound, VoucherProductGone,
)
from usecases.api.voucher.grant import AdaptyVoucherGrant, voucher_period_end
from usecases.api.voucher.models import RedeemVoucherRequest
from usecases.api.voucher.redeem import RedeemVoucherUseCase


async def stored_voucher(database, product_id: str = BASIC_YEAR.id, status=VoucherStatus.ACTIVE) -> VoucherKey:
    voucher = a_voucher(product_id, status)
    await database[VoucherKey.identity()].insert_one(voucher.serialize())
    return voucher


async def redeem(key: str, user_id: UUID, grant: RecordingGrant | None = None):
    """The use case as the endpoint runs it: errors come back in the response."""
    return await RedeemVoucherUseCase(grant=grant or RecordingGrant()).execute(
        RedeemVoucherRequest(user_id=user_id, key=key)
    )


def error_of(response) -> ApplicationError:
    assert response.has_errors()
    return response.get_error()


class TestRedeem:

    @pytest.mark.asyncio
    async def test_a_key_gives_its_product_for_its_period_and_is_redeemed_by_the_account(self):
        grant = RecordingGrant()
        with voucher_database() as database:
            user_id = stored_account(database)
            voucher = await stored_voucher(database, BASIC_YEAR.id)

            response = await redeem(displayed_voucher_key(voucher.key).lower(), user_id, grant)

            assert not response.has_errors(), response.errors
            ((given, product),) = grant.given
            assert product == Catalogue.entry(BASIC_YEAR)
            stored = stored_key(database, voucher.key)
            assert (stored.status, stored.redeemed_by) == (VoucherStatus.REDEEMED, user_id)
            assert stored.access_until == voucher_period_end(stored, product)
            assert response.value.product_id == BASIC_YEAR.id
            assert response.value.access_level == BASIC_YEAR.access_level
            assert response.value.period_months == BASIC_YEAR.period_months
            assert response.value.access_until == stored.access_until

    @pytest.mark.asyncio
    async def test_a_key_is_redeemed_once(self):
        grant = RecordingGrant()
        with voucher_database() as database:
            voucher = await stored_voucher(database)
            await redeem(voucher.key, stored_account(database), grant)

            again = await redeem(voucher.key, stored_account(database), grant)

            assert isinstance(error_of(again), VoucherKeyAlreadyRedeemed)
            assert error_of(again).status == 409
            assert len(grant.given) == 1

    @pytest.mark.asyncio
    async def test_of_two_accounts_redeeming_a_key_at_once_one_gets_it(self):
        grant = RecordingGrant()
        with voucher_database() as database:
            voucher = await stored_voucher(database)

            first, second = await asyncio.gather(redeem(voucher.key, stored_account(database), grant),
                                                 redeem(voucher.key, stored_account(database), grant))

            assert sorted([first.has_errors(), second.has_errors()]) == [False, True]
            assert len(grant.given) == 1
            assert stored_key(database, voucher.key).redeemed_by == grant.given[0][0].redeemed_by

    @pytest.mark.asyncio
    @pytest.mark.parametrize("status", [VoucherStatus.REVOKED])
    async def test_a_revoked_key_is_not_found(self, status):
        grant = RecordingGrant()
        with voucher_database() as database:
            voucher = await stored_voucher(database, status=status)

            response = await redeem(voucher.key, stored_account(database), grant)

            assert isinstance(error_of(response), VoucherKeyNotFound)
            assert error_of(response).status == 404
            assert grant.given == []
            assert stored_key(database, voucher.key).status == VoucherStatus.REVOKED

    @pytest.mark.asyncio
    @pytest.mark.parametrize("typed", ["unknown", "ABCD.*", None])
    async def test_an_unknown_or_malformed_key_is_not_found(self, typed):
        with voucher_database() as database:
            await stored_voucher(database)

            response = await redeem(typed or new_voucher_key(), stored_account(database))

            assert isinstance(error_of(response), VoucherKeyNotFound)


class TestGrantFailure:

    @pytest.mark.asyncio
    @pytest.mark.parametrize("failure", [ADAPTY_DOWN, RuntimeError("connection reset")])
    async def test_a_key_whose_subscription_was_not_given_is_active_again(self, failure):
        with voucher_database() as database:
            voucher = await stored_voucher(database)

            response = await redeem(voucher.key, stored_account(database), RecordingGrant(failure=failure))

            assert response.has_errors()
            stored = stored_key(database, voucher.key)
            assert (stored.status, stored.redeemed_by, stored.redeemed_at, stored.access_until) == (
                VoucherStatus.ACTIVE, None, None, None)

            retried = await redeem(voucher.key, stored_account(database))
            assert not retried.has_errors()

    def test_redemption_registers_with_adapty_under_the_voucher_store(self):
        grant = RedeemVoucherUseCase().grant

        assert isinstance(grant, AdaptyVoucherGrant) and grant.store == Store.VOUCHER

    @pytest.mark.asyncio
    @pytest.mark.parametrize("product_id", [SMALL_PACKAGE.id, "gone_from_the_catalogue"])
    async def test_a_key_of_a_product_no_longer_sold_as_a_subscription_stays_active(self, product_id):
        grant = RecordingGrant()
        with voucher_database() as database:
            voucher = await stored_voucher(database, product_id)

            response = await redeem(voucher.key, stored_account(database), grant)

            assert isinstance(error_of(response), VoucherProductGone)
            assert grant.given == []
            assert stored_key(database, voucher.key).status == VoucherStatus.ACTIVE

    @pytest.mark.asyncio
    async def test_a_monthly_key_gives_one_month(self):
        grant = RecordingGrant()
        with voucher_database() as database:
            voucher = await stored_voucher(database, BASIC_MONTH.id)

            response = await redeem(voucher.key, stored_account(database), grant)

            assert response.value.period_months == BASIC_MONTH.period_months


def in_days(days: int) -> datetime:
    return datetime.now(UTC) + timedelta(days=days)


class TestAccountThatHoldsASubscription:
    """Refused before the key is taken: the key stays ACTIVE and nothing is given."""

    @pytest.mark.asyncio
    @pytest.mark.parametrize("tier,access_level", [
        (ProfileTier.SUBSCRIPTION, BASIC_MONTH.access_level),
        (ProfileTier.SUBSCRIPTION, PREMIUM_YEAR.access_level),
        (ProfileTier.THIRD, BASIC_MONTH.access_level),
    ])
    async def test_a_running_subscription_refuses_the_key_and_keeps_it_active(self, tier, access_level):
        grant = RecordingGrant()
        with voucher_database() as database:
            user_id = stored_account(database, tier, active_until=in_days(10), access_level_id=access_level)
            voucher = await stored_voucher(database)

            response = await redeem(voucher.key, user_id, grant)

            assert isinstance(error_of(response), VoucherAccountSubscribed)
            assert error_of(response).status == 409
            assert grant.given == []
            stored = stored_key(database, voucher.key)
            assert (stored.status, stored.redeemed_by, stored.redeemed_at) == (VoucherStatus.ACTIVE, None, None)

    @pytest.mark.asyncio
    async def test_lifetime_access_refuses_the_key(self):
        grant = RecordingGrant()
        with voucher_database() as database:
            user_id = stored_account(database, ProfileTier.LIFETIME)
            voucher = await stored_voucher(database)

            response = await redeem(voucher.key, user_id, grant)

            assert isinstance(error_of(response), VoucherAccountSubscribed)
            assert stored_key(database, voucher.key).status == VoucherStatus.ACTIVE

    @pytest.mark.asyncio
    @pytest.mark.parametrize("tier,active_until", [
        (ProfileTier.SUBSCRIPTION, in_days(-1)),  # ran out
        (ProfileTier.CONSUMABLE_ACTIVE, in_days(10)),  # a data pack is not a subscription
    ])
    async def test_an_ended_subscription_or_a_data_pack_does_not_stand_in_the_way(self, tier, active_until):
        grant = RecordingGrant()
        with voucher_database() as database:
            user_id = stored_account(database, tier, active_until=active_until,
                                           access_level_id=BASIC_MONTH.access_level)
            voucher = await stored_voucher(database)

            response = await redeem(voucher.key, user_id, grant)

            assert not response.has_errors(), response.errors
            assert len(grant.given) == 1

    @pytest.mark.asyncio
    async def test_a_key_is_not_taken_for_an_account_that_is_not_there(self):
        grant = RecordingGrant()
        with voucher_database() as database:
            voucher = await stored_voucher(database)

            response = await redeem(voucher.key, uuid4(), grant)

            assert error_of(response).status == 404
            assert stored_key(database, voucher.key).status == VoucherStatus.ACTIVE
