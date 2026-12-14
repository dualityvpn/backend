"""
An account that entered a partner's code holds the catalogue's follower discount on its first paid purchase while
that purchase would be the partner's: within the window, not paid before, not the partner's own account.
"""
from contextlib import contextmanager
from datetime import timedelta
from decimal import Decimal
from typing import Iterator
from unittest.mock import patch
from uuid import uuid4

import pytest
from duality_config.catalog import InstalledConfig
from fastapi import FastAPI
from fastapi.testclient import TestClient

from application.web.endpoints import code as code_endpoints
from model.partner import Partner, PartnerAccount
from model.voucher import VoucherKey, VoucherStatus
from sdk.datetimes import as_utc
from sdk.usecase import ApplicationError
from tests.fakes.mongo import FakeDatabase
from tests.partner.partners import (CAMPAIGN, NOT_A_PARTNER, NOW, FakeAdaptyProfiles, account, entered_code,
                                   partner_database, partner_terms, window)
from tests.voucher.test_endpoints import user_token
from tests.voucher.vouchers import a_voucher
from usecases.api.partner.follower_discount import FollowerDiscountResponse, FollowerDiscountUseCase

MODULE = "usecases.api.partner.follower_discount"


class ClosableAdaptyProfiles(FakeAdaptyProfiles):
    """The profile reads of the partner tests, on a client that is closed after use."""

    def __init__(self, total_revenue_usd: Decimal | None, error: ApplicationError | None = None):
        super().__init__(total_revenue_usd)
        self.error = error
        self.closed = 0

    async def profile(self, customer_user_id):
        if self.error is not None:
            self.reads += 1
            raise self.error
        return await super().profile(customer_user_id)

    async def close(self) -> None:
        self.closed += 1


@contextmanager
def follower_database(revenue: Decimal | None = None,
                      error: ApplicationError | None = None) -> Iterator[FakeDatabase]:
    """The partner collections, and an Adapty profile with ``revenue`` (None: Adapty has no profile)."""
    adapty = ClosableAdaptyProfiles(revenue, error)
    with partner_database() as database, patch(f"{MODULE}.adapty_client", return_value=adapty):
        database.adapty = adapty
        yield database


async def discount_of(user_id, at=NOW) -> FollowerDiscountResponse:
    return await FollowerDiscountUseCase.follower_discount_of(user_id, at)


@pytest.mark.asyncio
class TestFollowerDiscount:

    async def test_a_follower_within_the_window_who_never_paid_holds_the_catalogues_discount(self):
        user_id = uuid4()
        terms = InstalledConfig.partners().follower_discount
        with follower_database() as database:
            entry = entered_code(database, user_id, NOW - timedelta(days=3))
            discount = await discount_of(user_id)

        assert discount == FollowerDiscountResponse(
            active=True, percent=terms.percent, expires_at=as_utc(entry.created_at) + window(),
            stripe_coupon_id=terms.stripe_coupon_id, app_store_offer_id=terms.app_store_offer_id,
            play_offer_id=terms.play_offer_id, telegram_stars=terms.telegram_stars)
        assert (database.adapty.reads, database.adapty.closed) == (1, 1)

    async def test_the_latest_partner_entry_sets_when_it_ends(self):
        user_id = uuid4()
        with follower_database() as database:
            entered_code(database, user_id, NOW - timedelta(days=20))
            latest = entered_code(database, user_id, NOW - timedelta(days=2))
            discount = await discount_of(user_id)

        assert discount.expires_at == as_utc(latest.created_at) + window()

    async def test_a_catalogue_without_a_follower_discount_gives_none_and_reads_nothing(self):
        user_id = uuid4()
        with follower_database() as database, partner_terms(follower_discount=None):
            entered_code(database, user_id, NOW - timedelta(days=1))
            discount = await discount_of(user_id)

        assert discount == FollowerDiscountResponse.none()
        assert database.adapty.reads == 0

    @pytest.mark.parametrize("entered", [None, "stale", "after", "not_a_partner"])
    async def test_without_a_partner_entry_in_the_window_there_is_none(self, entered):
        user_id = uuid4()
        with follower_database() as database:
            if entered == "stale":
                entered_code(database, user_id, NOW - window() - timedelta(seconds=1))
            if entered == "after":
                entered_code(database, user_id, NOW + timedelta(seconds=1))
            if entered == "not_a_partner":
                entered_code(database, user_id, NOW - timedelta(days=1), campaign_id=NOT_A_PARTNER)
            discount = await discount_of(user_id)

        assert not discount.active
        assert database.adapty.reads == 0

    async def test_the_discount_ends_with_the_window(self):
        user_id = uuid4()
        with follower_database() as database:
            entry = entered_code(database, user_id, NOW - timedelta(days=1))
            last = await discount_of(user_id, at=as_utc(entry.created_at) + window())
            after = await discount_of(user_id, at=as_utc(entry.created_at) + window() + timedelta(seconds=1))

        assert (last.active, after.active) == (True, False)

    async def test_an_account_whose_partner_is_decided_has_paid_and_holds_none(self):
        user_id = uuid4()
        with follower_database() as database:
            entry = entered_code(database, user_id, NOW - timedelta(days=2))
            database[PartnerAccount.identity()].docs.append(PartnerAccount(
                user_id=user_id, campaign_id=CAMPAIGN, referral_record_id=entry.uuid,
                first_paid_at=NOW - timedelta(days=1), first_transaction_id="tx-1").serialize())
            discount = await discount_of(user_id)

        assert not discount.active

    async def test_an_account_that_paid_before_holds_none(self):
        user_id = uuid4()
        with follower_database(revenue=Decimal("1.99")) as database:
            entered_code(database, user_id, NOW - timedelta(days=1))
            discount = await discount_of(user_id)

        assert not discount.active

    @pytest.mark.parametrize("revenue", [Decimal(0), Decimal("0.004")])
    async def test_an_adapty_profile_without_revenue_never_paid(self, revenue):
        user_id = uuid4()
        with follower_database(revenue=revenue) as database:
            entered_code(database, user_id, NOW - timedelta(days=1))
            discount = await discount_of(user_id)

        assert discount.active

    async def test_redeemed_vouchers_are_no_payment(self):
        user_id = uuid4()
        nominal = Decimal(str(InstalledConfig.voucher().reported_price))
        with follower_database(revenue=nominal * 2) as database:
            for _ in range(2):
                voucher = a_voucher(status=VoucherStatus.REDEEMED, redeemed_by=user_id)
                database[VoucherKey.identity()].docs.append(voucher.serialize())
            entered_code(database, user_id, NOW - timedelta(days=1))
            discount = await discount_of(user_id)

        assert discount.active

    async def test_when_adapty_cannot_be_read_there_is_none(self):
        user_id = uuid4()
        with follower_database(error=ApplicationError(status=503, message="down", error_source="adapty")) as database:
            entered_code(database, user_id, NOW - timedelta(days=1))
            discount = await discount_of(user_id)

        assert not discount.active
        assert database.adapty.closed == 1

    @pytest.mark.parametrize("own", ["account", "telegram"])
    async def test_the_partners_own_account_holds_none(self, own):
        with follower_database() as database:
            user = account(database, telegram_id=7001)
            partner_user_id = user.uuid if own == "account" else uuid4()
            database[Partner.identity()].docs.append(Partner(
                campaign_id=CAMPAIGN, user_id=partner_user_id, telegram_id=7001, bound_at=NOW).serialize())
            entered_code(database, user.uuid, NOW - timedelta(days=1))
            discount = await discount_of(user.uuid)

        assert not discount.active


class TestDiscountEndpoint:

    @pytest.fixture
    def client(self) -> TestClient:
        app = FastAPI()
        app.include_router(code_endpoints.router_v1)
        return TestClient(app)

    def test_the_discount_needs_a_user_token(self, client):
        assert client.get("/v1/code/discount").status_code in (401, 403)

    def test_the_account_of_the_token_gets_its_discount(self, client):
        user_id = uuid4()
        terms = InstalledConfig.partners().follower_discount
        with follower_database() as database, patch(f"{MODULE}.datetime") as clock:
            clock.now.return_value = NOW
            entered_code(database, user_id, NOW - timedelta(days=1))
            response = client.get("/v1/code/discount", headers=user_token(user_id))

        assert response.status_code == 200
        body = response.json()["data"]
        assert body["active"] is True and body["percent"] == terms.percent
        assert body["stripe_coupon_id"] == terms.stripe_coupon_id
        assert body["telegram_stars"] is terms.telegram_stars

    def test_an_account_without_a_code_gets_an_inactive_answer(self, client):
        with follower_database():
            response = client.get("/v1/code/discount", headers=user_token(uuid4()))

        assert response.status_code == 200
        assert response.json()["data"] == {"active": False, "percent": None, "expires_at": None,
                                           "stripe_coupon_id": None, "app_store_offer_id": None,
                                           "play_offer_id": None, "telegram_stars": False}
