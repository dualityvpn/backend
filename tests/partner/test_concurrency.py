"""
Two payments of one account at once: the unique indexes decide. One decision of the account, one payment number per
payment, the loser alerted for a replay, nothing counted twice. The collections enforce the service's declared
unique indexes and let two upserts race (test.fakes.mongo.IndexedFakeDatabase); the repository has no real MongoDB.
"""
import asyncio
from datetime import date, timedelta
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from pymongo.errors import DuplicateKeyError

from adapters.adapty.event import AdaptyEventType
from model.partner import Partner, PartnerAccount, PartnerSale, PartnerSaleKind
from tests.adapty_v2.adapty_fakes import build_request
from tests.partner.partners import (CAMPAIGN, NOW, a_sale, entered_code, partner_database, stored_accounts,
                                   stored_sales)
from usecases.api.admin.partners.stats import PartnerStatsUseCase
from usecases.api.partner.base import BasePartnerUseCase
from usecases.api.partner.models import PartnerStatsRequest
from usecases.api.subscription.adapty_v2 import processor as processor_module

# One purchase as Adapty reports it; its price is the profile's whole revenue, so it is a first paid purchase.
AMOUNTS = {"price_usd": 9.99, "proceeds_usd": 6.99, "net_revenue_usd": 5.83}
PURCHASED_AT = NOW


def purchase(user_id, transaction_id: str):
    request = build_request(AdaptyEventType.SUBSCRIPTION_STARTED, user_id, store="app_store",
                            vendor_product_id="p", transaction_id=transaction_id,
                            original_transaction_id=transaction_id, **AMOUNTS)
    request.event.event_datetime = PURCHASED_AT
    return request


@pytest.fixture
def alert(monkeypatch) -> AsyncMock:
    sent = AsyncMock()
    monkeypatch.setattr(processor_module, "alert", sent)
    return sent


async def webhook(request) -> None:
    await processor_module.ProcessAdaptyEventV2UseCase()._record_partner_sale(request)


@pytest.mark.asyncio
class TestTwoFirstPaymentsAtOnce:

    async def test_one_decision_one_numbered_sale_and_the_loser_is_alerted(self, alert):
        user_id = uuid4()
        with partner_database(indexed=True) as database:
            entered_code(database, user_id, NOW - timedelta(days=1))
            first, second = purchase(user_id, "tx-a"), purchase(user_id, "tx-b")
            await asyncio.gather(webhook(first), webhook(second))
            accounts, sales = stored_accounts(database), stored_sales(database)
            report = await PartnerStatsUseCase().execute(PartnerStatsRequest(start=date(2026, 11, 1),
                                                                              end=date(2026, 12, 1)))

        (account,) = accounts
        assert (account.user_id, account.campaign_id, account.first_transaction_id) == (user_id, CAMPAIGN, "tx-a")
        (sale,) = sales
        assert (sale.transaction_id, sale.payment_number) == ("tx-a", 1)
        (_, marker, text), fields = alert.await_args
        assert marker == "PARTNER_SALE_NOT_RECORDED" and second.event_id in text
        assert "concurrent payment" in fields["error"]
        (campaign,) = report.value.campaigns
        assert (campaign.sales, campaign.paying_accounts, campaign.share_usd) == (1, 1, sale.share_usd)

    async def test_the_replayed_loser_takes_the_next_number(self, alert):
        user_id = uuid4()
        with partner_database(indexed=True) as database:
            entered_code(database, user_id, NOW - timedelta(days=1))
            second = purchase(user_id, "tx-b")
            await asyncio.gather(webhook(purchase(user_id, "tx-a")), webhook(second))
            await webhook(second)
            sales = stored_sales(database)

        assert [(sale.transaction_id, sale.payment_number) for sale in sales] == [("tx-a", 1), ("tx-b", 2)]
        assert alert.await_count == 1

    async def test_an_account_decided_by_a_concurrent_payment_is_read_back(self):
        user_id = uuid4()
        decision = PartnerAccount(user_id=user_id, campaign_id=CAMPAIGN, referral_record_id=uuid4(),
                                  first_paid_at=NOW, first_transaction_id="tx-a")
        mine = decision.model_copy(update={"campaign_id": None, "first_transaction_id": "tx-b"})
        with partner_database(indexed=True):
            stored = await asyncio.gather(BasePartnerUseCase.decide_once(decision),
                                          BasePartnerUseCase.decide_once(mine))

        assert [account.first_transaction_id for account in stored] == ["tx-a", "tx-a"]


@pytest.mark.asyncio
class TestDeclaredUniqueIndexes:
    """What the fake enforces is what application.setup.indexes declares."""

    async def test_a_transaction_has_one_entry_of_each_kind(self):
        sale = a_sale(transaction_id="tx-1")
        with partner_database(indexed=True) as database:
            collection = database[PartnerSale.identity()]
            await collection.insert_one(sale.serialize())
            await collection.insert_one(a_sale(transaction_id="tx-1", kind=PartnerSaleKind.REFUND).serialize())
            with pytest.raises(DuplicateKeyError):
                await collection.insert_one(a_sale(transaction_id="tx-1").serialize())

    async def test_a_payment_number_is_unique_but_unnumbered_payments_are_not(self):
        user_id = uuid4()
        numbered = [a_sale(user_id=user_id) for _ in range(2)]
        unnumbered = [a_sale(user_id=user_id).model_copy(update={"payment_number": None}) for _ in range(2)]
        with partner_database(indexed=True) as database:
            collection = database[PartnerSale.identity()]
            for sale in unnumbered + numbered[:1]:
                await collection.insert_one(sale.serialize())
            with pytest.raises(DuplicateKeyError):
                await collection.insert_one(numbered[1].serialize())

    async def test_an_account_has_one_decision(self):
        user_id = uuid4()
        account = PartnerAccount(user_id=user_id, campaign_id=None, referral_record_id=None, first_paid_at=NOW,
                                 first_transaction_id="tx")
        with partner_database(indexed=True) as database:
            await database[PartnerAccount.identity()].insert_one(account.serialize())
            with pytest.raises(DuplicateKeyError):
                await database[PartnerAccount.identity()].insert_one(account.serialize())

    async def test_a_campaign_has_one_partner_and_a_telegram_account_one_campaign(self):
        partner = Partner(campaign_id=CAMPAIGN, telegram_id=7, invite_id=uuid4(), bound_at=NOW)
        with partner_database(indexed=True) as database:
            collection = database[Partner.identity()]
            await collection.insert_one(partner.serialize())
            with pytest.raises(DuplicateKeyError):
                await collection.insert_one(partner.model_copy(update={"telegram_id": 8}).serialize())
            with pytest.raises(DuplicateKeyError):
                await collection.insert_one(partner.model_copy(update={"campaign_id": "creator_boris"}).serialize())
