"""
Voucher keys an operator gives a partner (a batch at a time) to give away: the operator's explicit act, the cabinet's
list of them with their status, only the partner's own, and nothing of the accounts that redeemed them. A redemption
is a payment of the voucher store, which is never a partner's sale.
"""
import re
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest
from duality_config.catalog import Store

from model.voucher import WHOLESALE_CURRENCY, VoucherBatch, VoucherKey, VoucherStatus, new_voucher_key
from tests.fakes.catalog import BASIC_YEAR
from tests.partner.partners import (CAMPAIGN, NOT_A_PARTNER, NOW, OTHER_CAMPAIGN, account, entered_code,
                                   partner_database, stored_sales, webhook)
from tests.partner.test_cabinet import cabinet
from tests.partner.test_display_name import a_partner
from tests.partner.test_record_sale import record
from tests.voucher.test_endpoints import user_token
from tests.voucher.vouchers import WHOLESALE_PRICE
from usecases.api.admin.vouchers.partner import GiveVoucherBatchToPartnerUseCase, TakeVoucherBatchFromPartnerUseCase
from usecases.api.admin.vouchers.revoke import RevokeVoucherBatchUseCase
from usecases.api.partner.exceptions import NotAPartnerCampaign, PartnerCampaignNotFound, PartnerNotBound
from usecases.api.partner.keys import ListPartnerKeysUseCase
from usecases.api.partner.models import PartnerAccountRequest
from usecases.api.voucher.exceptions import VoucherBatchNotFound, VoucherBatchOfAnotherPartner
from usecases.api.voucher.models import (GiveVoucherBatchToPartnerRequest, RevokeVoucherBatchRequest,
                                         TakeVoucherBatchFromPartnerRequest)

KEY_FORM = r"^[A-Z2-9]{4}-[A-Z2-9]{4}-[A-Z2-9]{4}-[A-Z2-9]{4}$"


def a_batch(database, count: int = 3, product_id: str = BASIC_YEAR.id) -> tuple[VoucherBatch, list[VoucherKey]]:
    """A batch of ``count`` active keys, as the batch use case stores it, given to no partner."""
    batch = VoucherBatch(reseller="giveaway", product_id=product_id, count=count, wholesale_price=WHOLESALE_PRICE,
                         wholesale_currency=WHOLESALE_CURRENCY)
    database[VoucherBatch.identity()].docs.append(batch.serialize())
    keys = [VoucherKey(key=new_voucher_key(), product_id=product_id, batch_id=batch.batch_id, reseller=batch.reseller,
                       wholesale_price=batch.wholesale_price, wholesale_currency=batch.wholesale_currency)
            for _ in range(count)]
    database[VoucherKey.identity()].docs.extend(key.serialize() for key in keys)
    return batch, keys


def redeemed(database, key: VoucherKey, by: UUID, at: datetime) -> None:
    """The key redeemed, as the redemption writes it."""
    for doc in database[VoucherKey.identity()].docs:
        if doc["uuid"] == str(key.uuid):
            doc.update(status=VoucherStatus.REDEEMED.value, redeemed_by=str(by), redeemed_at=at.isoformat(),
                       access_until=(at + timedelta(days=365)).isoformat())


async def give(batch_id: UUID, campaign_id: str = CAMPAIGN):
    return await GiveVoucherBatchToPartnerUseCase().execute(
        GiveVoucherBatchToPartnerRequest(batch_id=batch_id, campaign_id=campaign_id))


async def take(batch_id: UUID):
    return await TakeVoucherBatchFromPartnerUseCase().execute(TakeVoucherBatchFromPartnerRequest(batch_id=batch_id))


async def keys_of(user_id: UUID):
    return await ListPartnerKeysUseCase().execute(PartnerAccountRequest(user_id=user_id))


@pytest.mark.asyncio
class TestGiving:

    async def test_the_operator_gives_a_batch_to_a_partner(self):
        with partner_database() as database:
            a_partner(database)
            batch, _ = a_batch(database)
            summary = (await give(batch.batch_id)).value
            stored = VoucherBatch.model_validate(database[VoucherBatch.identity()].docs[0])
        assert summary.partner_campaign_id == CAMPAIGN and summary.active == 3
        assert stored.partner_campaign_id == CAMPAIGN and stored.partner_assigned_at is not None

    async def test_giving_it_to_the_same_partner_again_keeps_the_first_time(self):
        with partner_database() as database:
            a_partner(database)
            batch, _ = a_batch(database)
            first = (await give(batch.batch_id)).value
            again = (await give(batch.batch_id)).value
        assert again.partner_assigned_at == first.partner_assigned_at

    async def test_a_batch_of_another_partner_is_refused_until_taken_back(self):
        with partner_database() as database:
            a_partner(database)
            a_partner(database, campaign_id=OTHER_CAMPAIGN)
            batch, _ = a_batch(database)
            await give(batch.batch_id)
            refused = await give(batch.batch_id, OTHER_CAMPAIGN)
            taken = (await take(batch.batch_id)).value
            moved = (await give(batch.batch_id, OTHER_CAMPAIGN)).value
        assert isinstance(refused.get_error(), VoucherBatchOfAnotherPartner)
        assert taken.partner_campaign_id is None and moved.partner_campaign_id == OTHER_CAMPAIGN

    @pytest.mark.parametrize("campaign_id,error", [(NOT_A_PARTNER, NotAPartnerCampaign),
                                                   ("creator_nobody", PartnerCampaignNotFound)])
    async def test_only_a_campaign_with_a_partner_gets_a_batch(self, campaign_id, error):
        with partner_database() as database:
            a_partner(database)
            batch, _ = a_batch(database)
            response = await give(batch.batch_id, campaign_id)
            stored = VoucherBatch.model_validate(database[VoucherBatch.identity()].docs[0])
        assert isinstance(response.get_error(), error) and stored.partner_campaign_id is None

    async def test_an_unknown_batch_is_not_found(self):
        with partner_database() as database:
            a_partner(database)
            given, taken = await give(uuid4()), await take(uuid4())
        assert isinstance(given.get_error(), VoucherBatchNotFound)
        assert isinstance(taken.get_error(), VoucherBatchNotFound)


@pytest.mark.asyncio
class TestTheCabinetList:

    async def test_the_partner_sees_the_keys_with_their_status_and_no_account(self):
        with partner_database() as database:
            partner = a_partner(database)
            batch, keys = a_batch(database)
            customer = uuid4()
            redeemed(database, keys[0], customer, NOW)
            await give(batch.batch_id)
            listed = (await keys_of(partner.user_id)).value.keys

        assert [view.status for view in listed] == [VoucherStatus.ACTIVE, VoucherStatus.ACTIVE,
                                                    VoucherStatus.REDEEMED]
        assert all(view.given_at is not None and view.product_id == BASIC_YEAR.id for view in listed)
        assert listed[2].redeemed_at == NOW and listed[0].redeemed_at is None
        assert listed[2].key.replace("-", "") == keys[0].key
        assert all(re.match(KEY_FORM, view.key) for view in listed)
        dumped = repr([view.model_dump() for view in listed])
        assert str(customer) not in dumped and "redeemed_by" not in dumped and "access_until" not in dumped

    async def test_redeemed_keys_come_latest_first_after_the_active_ones(self):
        with partner_database() as database:
            partner = a_partner(database)
            batch, keys = a_batch(database)
            redeemed(database, keys[0], uuid4(), NOW - timedelta(days=2))
            redeemed(database, keys[1], uuid4(), NOW)
            await give(batch.batch_id)
            listed = (await keys_of(partner.user_id)).value.keys
        assert [view.key.replace("-", "") for view in listed] == [keys[2].key, keys[1].key, keys[0].key]

    async def test_revoked_keys_are_shown_revoked_and_last(self):
        with partner_database() as database:
            partner = a_partner(database)
            revoked_batch, _ = a_batch(database, count=2)
            live_batch, _ = a_batch(database, count=1)
            await give(revoked_batch.batch_id)
            await give(live_batch.batch_id)
            await RevokeVoucherBatchUseCase().execute(RevokeVoucherBatchRequest(batch_id=revoked_batch.batch_id))
            listed = (await keys_of(partner.user_id)).value.keys
        assert [view.status for view in listed] == [VoucherStatus.ACTIVE, VoucherStatus.REVOKED,
                                                    VoucherStatus.REVOKED]

    async def test_a_partner_sees_only_the_batches_given_to_his_campaign(self):
        with partner_database() as database:
            anna = a_partner(database)
            boris = a_partner(database, campaign_id=OTHER_CAMPAIGN)
            annas, annas_keys = a_batch(database, count=2)
            boris_batch, _ = a_batch(database, count=1)
            a_batch(database, count=4)  # given to nobody
            await give(annas.batch_id)
            await give(boris_batch.batch_id, OTHER_CAMPAIGN)
            for_anna = (await keys_of(anna.user_id)).value.keys
            for_boris = (await keys_of(boris.user_id)).value.keys
        assert sorted(view.key.replace("-", "") for view in for_anna) == sorted(key.key for key in annas_keys)
        assert len(for_boris) == 1

    async def test_a_batch_taken_back_leaves_the_cabinet(self):
        with partner_database() as database:
            partner = a_partner(database)
            batch, _ = a_batch(database)
            await give(batch.batch_id)
            await take(batch.batch_id)
            listed = (await keys_of(partner.user_id)).value.keys
        assert listed == []

    async def test_an_account_of_no_partner_is_refused(self):
        with partner_database() as database:
            user = account(database)
            response = await keys_of(user.uuid)
        assert isinstance(response.get_error(), PartnerNotBound)


@pytest.mark.asyncio
class TestNoSale:

    async def test_redeeming_a_given_key_is_no_sale_of_the_partner(self):
        """Even for an account that entered the partner's code: the voucher store is never a partner's sale."""
        user_id = uuid4()
        with partner_database() as database:
            a_partner(database)
            batch, keys = a_batch(database)
            await give(batch.batch_id)
            entered_code(database, user_id, NOW - timedelta(days=1))
            redeemed(database, keys[0], user_id, NOW)
            await record(webhook(user_id, store=Store.VOUCHER.value))
        assert stored_sales(database) == []


class TestEndpoint:

    def test_the_cabinet_route_lists_the_partners_keys(self):
        with cabinet() as (client, database):
            partner = a_partner(database)
            batch, _ = a_batch(database, count=2)
            database[VoucherBatch.identity()].docs[0].update(partner_campaign_id=CAMPAIGN,
                                                             partner_assigned_at=datetime.now(UTC).isoformat())
            answer = client.get("/v1/partner/keys", headers=user_token(partner.user_id))
            unauthorised = client.get("/v1/partner/keys")
        assert answer.status_code == 200
        keys = answer.json()["data"]["keys"]
        assert len(keys) == 2 and {key["status"] for key in keys} == {"active"}
        assert unauthorised.status_code in (401, 403)

    def test_an_account_of_no_partner_gets_404(self):
        with cabinet() as (client, database):
            user = account(database)
            answer = client.get("/v1/partner/keys", headers=user_token(user.uuid))
        assert answer.status_code == 404 and answer.json()["errors"][0]["code"] == 16004
