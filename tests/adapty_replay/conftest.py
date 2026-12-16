"""Conftest for the Adapty webhook replay tests."""

from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest


from duality_config.catalog import Product, Store

from tests.adapty_v2.adapty_fakes import DASHBOARD_PREMIUM
from tests.fakes.accounts import Accounts
from tests.fakes.catalog import BASIC_MONTH, Catalogue
from tests.fakes.mongo import FakeDatabase
from tests.adapty_v2.lifetime_matrix import Env, TrafficState
from adapters.adapty.event import EventModel
from model.partner import FollowerPremiumTrial, Partner, PartnerAccount, PartnerSale
from model.voucher import VoucherKey
from model.referral import ReferralRecord
from model.referral.deferred_reward import DeferredReferrerReward
from model.traffic.package import PackageID
from model.traffic.package_code import package_code
from model.traffic.catalogue import package_factory
from sdk.repository.mongo import MongoRepository
from tests.partner.partners import FakeAdaptyProfiles
from usecases.api.partner import base as partner_base
from usecases.api.partner import record_sale as partner_record_sale
from usecases.api.referral import base as referral_base
from usecases.api.subscription.adapty_purchase import RecordedPurchase
from usecases.api.subscription.adapty_v2 import ProcessAdaptyEventV2Request
from usecases.api.subscription.adapty_v2 import processor as processor_module
from usecases.api.subscription.adapty_v2.events import external_stores
from usecases.api.subscription.adapty_v2.validators import deduplication

NOW = datetime.now(UTC).replace(microsecond=0)



def in_days(days: float) -> datetime:
    return NOW + timedelta(days=days)


def iso(moment: datetime | None) -> str | None:
    if moment is None:
        return None
    return moment.strftime("%Y-%m-%dT%H:%M:%S.000000+0000")


def product(store: str, item: Product) -> dict:
    """Event properties naming a catalogue product the way the store reports it."""
    if store == Store.STRIPE.value:
        stripe = item.stores.stripe
        return {"store": store, "vendor_product_id": stripe.product_id, "base_plan_id": stripe.price_id}
    if store == Store.PLAY_STORE.value and item.period_months:
        return {"store": store, "vendor_product_id": item.stores.play_store,
                "base_plan_id": Catalogue.play_base_plan_id(item)}
    return {"store": store, "vendor_product_id": Catalogue.store_product_id(item, store)}


class Webhook:
    """One account receiving Adapty webhooks through ProcessAdaptyEventV2UseCase."""

    def __init__(self, env: Env, database: FakeDatabase, purchases: dict):
        self.env = env
        self.database = database
        self.purchases = purchases
        self.responses = []
        self.sent = 0

    @property
    def tier(self) -> dict:
        return self.env.tier_doc()

    @property
    def active_until(self) -> datetime | None:
        value = self.tier["active_until"]
        if value is None:
            return None
        return datetime.fromisoformat(value).astimezone(UTC)

    @property
    def traffic(self) -> TrafficState:
        return self.env.traffic

    @property
    def records(self) -> list:
        return self.database["adapty_processed_events"].docs

    def body(self, event_type: str, event_id: str | None, props: dict) -> dict:
        self.sent += 1
        return {
            "idfa": "", "idfv": "", "email": None, "event_type": event_type,
            "profile_id": "00000000-0000-4000-8000-000000000008", "user_agent": None, "attributions": {},
            "advertising_id": None, "event_datetime": iso(NOW), "integration_ids": {}, "user_attributes": {},
            "customer_user_id": str(self.env.user_id),
            "event_properties": {
                "profile_id": "00000000-0000-4000-8000-000000000008", "currency": "USD",
                "environment": "Production", "store_country": "US", "event_datetime": iso(NOW),
                "profile_event_id": event_id or f"event-{self.sent}", "profile_total_revenue_usd": 0.0,
                "profile_has_access_level": True, "purchase_date": iso(NOW), "original_purchase_date": iso(NOW),
                **props,
            },
            "event_api_version": 1, "profile_install_datetime": iso(NOW - timedelta(days=40)),
            "profiles_sharing_access_level": None,
        }

    async def post(self, body: dict):
        request = ProcessAdaptyEventV2Request(event=EventModel.model_validate(body))
        response = await processor_module.ProcessAdaptyEventV2UseCase().execute(request)
        self.responses.append(response)
        return response

    def subscription_body(self, event_type, store, item: Product, until, transaction="tx-1", event_id=None, **props):
        return self.body(event_type, event_id, {
            **product(store, item), "transaction_id": transaction, "original_transaction_id": "tx-1",
            "subscription_expires_at": iso(until), "price_usd": item.price_usd, "proceeds_usd": item.price_usd,
            **props,
        })

    async def subscription(self, event_type, store, item: Product, until, transaction="tx-1", event_id=None, **props):
        return await self.post(self.subscription_body(event_type, store, item, until, transaction, event_id,
                                                      **props))

    async def access_level(self, store, item: Product, level, is_active, until, transaction="tx-1", event_id=None,
                           **props):
        return await self.post(self.body("access_level_updated", event_id, {
            **product(store, item), "transaction_id": transaction, "original_transaction_id": "tx-1",
            "access_level_id": level, "is_active": is_active, "is_lifetime": False, "is_refund": False,
            "will_renew": True, "is_in_grace_period": False, "starts_at": iso(NOW), "activated_at": iso(NOW),
            "renewed_at": iso(NOW), "expires_at": iso(until), "subscription_expires_at": iso(until), **props,
        }))

    async def purchase(self, event_type, store, item: Product, transaction="tx-p", event_id=None, **props):
        return await self.post(self.body(event_type, event_id, {
            **product(store, item), "transaction_id": transaction, "original_transaction_id": transaction,
            "subscription_expires_at": None, "price_usd": item.price_usd, "proceeds_usd": item.price_usd, **props,
        }))

    async def lifetime_grant(self):
        return await self.post(self.body("access_level_updated", None, {
            "store": "adapty", "vendor_product_id": DASHBOARD_PREMIUM, "transaction_id": "dashboard",
            "original_transaction_id": "dashboard", "access_level_id": "premium", "is_active": True,
            "is_lifetime": True, "is_refund": False, "will_renew": False, "is_in_grace_period": False,
            "starts_at": iso(NOW), "activated_at": iso(NOW), "renewed_at": iso(NOW),
        }))

    async def subscribe(self, store, item: Product = BASIC_MONTH, level="basic", until=None):
        until = until or in_days(30)
        await self.subscription("subscription_started", store, item, until)
        await self.access_level(store, item, level, True, until)
        return until

    def record_purchase(self, transaction: str, level: str, until: datetime) -> None:
        self.purchases[transaction] = RecordedPurchase(level, until)


@pytest.fixture
def default_traffic():
    """Traffic of a fresh account: the default package."""
    return TrafficState(limit=package_factory(PackageID.DEFAULT).size, package_id=package_code(PackageID.DEFAULT))


@pytest.fixture
def webhook(monkeypatch, default_traffic):
    """A fresh account and the Adapty webhook use case with in-memory storage."""
    env = Env(monkeypatch, Accounts.with_tier(uuid=uuid4()), default_traffic)
    database = FakeDatabase()
    purchases = {}

    async def recorded_purchase(store, transaction_id):
        return purchases.get(transaction_id)

    monkeypatch.setattr(deduplication, "get_db_gateway", lambda **_: database)
    monkeypatch.setattr(processor_module, "get_herald", lambda: AsyncMock())
    # The referrer's reward of a payment reads the referral collections of the same database.
    monkeypatch.setattr(referral_base, "get_referral_record_storage",
                        lambda: MongoRepository(gateway=database, instance=ReferralRecord))
    monkeypatch.setattr(referral_base, "get_deferred_reward_storage",
                        lambda: MongoRepository(gateway=database, instance=DeferredReferrerReward))
    monkeypatch.setattr(external_stores, "recorded_purchase", recorded_purchase)
    monkeypatch.setattr(partner_base, "get_partner_sale_storage",
                        lambda: MongoRepository(gateway=database, instance=PartnerSale))
    monkeypatch.setattr(partner_base, "get_referral_record_storage",
                        lambda: MongoRepository(gateway=database, instance=ReferralRecord))
    monkeypatch.setattr(partner_base, "get_partner_account_storage",
                        lambda: MongoRepository(gateway=database, instance=PartnerAccount))
    monkeypatch.setattr(partner_base, "get_voucher_key_storage",
                        lambda: MongoRepository(gateway=database, instance=VoucherKey))
    monkeypatch.setattr(partner_base, "get_deferred_reward_storage",
                        lambda: MongoRepository(gateway=database, instance=DeferredReferrerReward))
    monkeypatch.setattr(partner_base, "get_follower_premium_trial_storage",
                        lambda: MongoRepository(gateway=database, instance=FollowerPremiumTrial))
    # No partner bound: the partner's own account is no question (tests/partner/test_fraud_guard.py).
    monkeypatch.setattr(partner_base, "get_partner_storage",
                        lambda: MongoRepository(gateway=database, instance=Partner))
    # No profile until a test gives one: a partner's first purchase needs it.
    database.adapty = FakeAdaptyProfiles(None)
    monkeypatch.setattr(partner_record_sale, "adapty_client", lambda: database.adapty)
    return Webhook(env, database, purchases)
