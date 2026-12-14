"""Voucher batches: made for a reseller with distinct keys, counted by status, revoked while not redeemed."""
from decimal import Decimal
from unittest.mock import patch
from uuid import uuid4

import pytest

from model.voucher import (
    KEY_LENGTH, WHOLESALE_CURRENCY, VoucherBatch, VoucherStatus, new_voucher_key, normalized_voucher_key,
)
from tests.fakes.catalog import BASIC_MONTH, BASIC_YEAR, SMALL_PACKAGE
from tests.fakes.mongo import FakeDatabase
from tests.voucher.vouchers import (
    WHOLESALE_PRICE, RecordingGrant, stored_account, stored_key, stored_keys, voucher_database,
)
from usecases.api.admin.vouchers import create_batch as create_batch_module
from usecases.api.admin.vouchers.create_batch import CreateVoucherBatchUseCase
from usecases.api.admin.vouchers.list_batches import ListVoucherBatchesUseCase
from usecases.api.admin.vouchers.revoke import RevokeVoucherBatchUseCase, RevokeVoucherKeyUseCase
from usecases.api.voucher.exceptions import (
    UnknownVoucherProduct, VoucherBatchNotFound, VoucherKeyAlreadyRedeemed, VoucherKeyNotFound,
)
from usecases.api.voucher.models import (
    CreateVoucherBatchRequest, ListVoucherBatchesRequest, RedeemVoucherRequest, RevokeVoucherBatchRequest,
    RevokeVoucherKeyRequest,
)
from usecases.api.voucher.products import voucher_product_ids
from usecases.api.voucher.redeem import RedeemVoucherUseCase


async def create_batch(product_id: str = BASIC_YEAR.id, count: int = 5, reseller: str = "shop-1"):
    return await CreateVoucherBatchUseCase().execute(
        CreateVoucherBatchRequest(product_id=product_id, count=count, reseller=reseller,
                                  wholesale_price=WHOLESALE_PRICE)
    )


async def redeem(database: FakeDatabase, key: str):
    """Redeemed by a new free account."""
    user_id = stored_account(database)
    return await RedeemVoucherUseCase(grant=RecordingGrant()).execute(RedeemVoucherRequest(user_id=user_id, key=key))


class TestCreateBatch:

    @pytest.mark.asyncio
    async def test_a_batch_has_its_count_of_distinct_active_keys_returned_once(self):
        with voucher_database() as database:
            response = await create_batch(BASIC_YEAR.id, count=200)

            assert not response.has_errors(), response.errors
            batch = response.value
            keys = [normalized_voucher_key(shown) for shown in batch.keys]
            assert len(set(keys)) == batch.count == 200
            stored = stored_keys(database)
            assert sorted(voucher.key for voucher in stored) == sorted(keys)
            assert all(len(voucher.key) == KEY_LENGTH for voucher in stored)
            assert {(v.status, v.batch_id, v.product_id, v.reseller, v.wholesale_price, v.wholesale_currency)
                    for v in stored} == {
                (VoucherStatus.ACTIVE, batch.batch_id, BASIC_YEAR.id, "shop-1", WHOLESALE_PRICE, WHOLESALE_CURRENCY)}
            (stored_batch,) = [VoucherBatch.model_validate(doc) for doc in database[VoucherBatch.identity()].docs]
            assert (stored_batch.batch_id, stored_batch.count) == (batch.batch_id, 200)
            assert (stored_batch.wholesale_price, stored_batch.wholesale_currency) == (
                WHOLESALE_PRICE, WHOLESALE_CURRENCY)
            assert (batch.wholesale_price, batch.wholesale_currency) == (WHOLESALE_PRICE, WHOLESALE_CURRENCY)

    @pytest.mark.asyncio
    async def test_a_drawn_key_that_exists_is_drawn_again(self):
        with voucher_database() as database:
            existing = (await create_batch(count=1)).value
            taken = normalized_voucher_key(existing.keys[0])
            fresh = new_voucher_key()
            with patch.object(create_batch_module, "new_voucher_key", side_effect=[taken, fresh]):
                response = await create_batch(count=1)

            assert [normalized_voucher_key(key) for key in response.value.keys] == [fresh]
            assert len(stored_keys(database)) == 2

    @pytest.mark.asyncio
    @pytest.mark.parametrize("product_id", [SMALL_PACKAGE.id, "no_such_product"])
    async def test_only_a_subscription_of_the_catalogue_can_be_a_voucher(self, product_id):
        with voucher_database() as database:
            response = await create_batch(product_id)

            assert isinstance(response.get_error(), UnknownVoucherProduct)
            assert stored_keys(database) == []

    def test_the_voucher_products_are_the_catalogue_subscriptions(self):
        products = voucher_product_ids()
        assert {BASIC_MONTH.id, BASIC_YEAR.id} <= set(products)
        assert SMALL_PACKAGE.id not in products

    @pytest.mark.parametrize("fields", [
        {"count": 0}, {"count": 1001}, {"reseller": "Ivan Petrov"}, {"reseller": "ivan@example.com"}, {"reseller": ""},
        {"wholesale_price": "0"}, {"wholesale_price": "-1"}, {"wholesale_price": "4.505"},
        {"wholesale_price": "four"}, {"wholesale_price": None}, {"wholesale_currency": "usd"},
        {"wholesale_currency": "DOLLAR"},
    ])
    def test_a_batch_request_out_of_bounds_is_refused(self, fields):
        with pytest.raises(ValueError):
            CreateVoucherBatchRequest(**{"product_id": BASIC_YEAR.id, "count": 1, "reseller": "shop-1",
                                         "wholesale_price": "4.50", **fields})

    def test_a_wholesale_price_is_required_and_in_usd_unless_said_otherwise(self):
        with pytest.raises(ValueError):
            CreateVoucherBatchRequest(product_id=BASIC_YEAR.id, count=1, reseller="shop-1")
        request = CreateVoucherBatchRequest(product_id=BASIC_YEAR.id, count=1, reseller="shop-1",
                                            wholesale_price="4.5")
        assert (request.wholesale_price, request.wholesale_currency) == (Decimal("4.50"), "USD")


class TestStatsAndRevocation:

    @pytest.mark.asyncio
    async def test_batches_are_listed_with_their_counts_by_status(self):
        with voucher_database() as database:
            batch = (await create_batch(count=3)).value
            await redeem(database, batch.keys[0])
            await RevokeVoucherKeyUseCase().execute(RevokeVoucherKeyRequest(key=batch.keys[1]))

            listed = (await ListVoucherBatchesUseCase().execute(ListVoucherBatchesRequest())).value.batches

            (summary,) = listed
            assert (summary.batch_id, summary.count, summary.active, summary.redeemed, summary.revoked) == (
                batch.batch_id, 3, 1, 1, 1)
            assert (summary.wholesale_price, summary.wholesale_currency) == (WHOLESALE_PRICE, WHOLESALE_CURRENCY)

    @pytest.mark.asyncio
    async def test_revoking_a_batch_revokes_its_active_keys_and_leaves_redeemed_ones(self):
        with voucher_database() as database:
            batch = (await create_batch(count=3)).value
            other = (await create_batch(count=1)).value
            await redeem(database, batch.keys[0])

            response = await RevokeVoucherBatchUseCase().execute(RevokeVoucherBatchRequest(batch_id=batch.batch_id))

            assert (response.value.active, response.value.redeemed, response.value.revoked) == (0, 1, 2)
            assert stored_key(database, normalized_voucher_key(batch.keys[0])).status == VoucherStatus.REDEEMED
            assert stored_key(database, normalized_voucher_key(other.keys[0])).status == VoucherStatus.ACTIVE
            assert (await redeem(database, batch.keys[1])).get_error().status == 404

    @pytest.mark.asyncio
    async def test_an_unknown_batch_is_not_found(self):
        with voucher_database():
            response = await RevokeVoucherBatchUseCase().execute(RevokeVoucherBatchRequest(batch_id=uuid4()))
            assert isinstance(response.get_error(), VoucherBatchNotFound)

    @pytest.mark.asyncio
    async def test_a_key_is_revoked_while_not_redeemed(self):
        with voucher_database() as database:
            batch = (await create_batch(count=2)).value
            await redeem(database, batch.keys[0])

            redeemed = await RevokeVoucherKeyUseCase().execute(RevokeVoucherKeyRequest(key=batch.keys[0]))
            revoked = await RevokeVoucherKeyUseCase().execute(RevokeVoucherKeyRequest(key=batch.keys[1]))
            unknown = await RevokeVoucherKeyUseCase().execute(RevokeVoucherKeyRequest(key=new_voucher_key()))

            assert isinstance(redeemed.get_error(), VoucherKeyAlreadyRedeemed)
            assert revoked.value.status == VoucherStatus.REVOKED
            assert stored_key(database, normalized_voucher_key(batch.keys[1])).status == VoucherStatus.REVOKED
            assert isinstance(unknown.get_error(), VoucherKeyNotFound)
