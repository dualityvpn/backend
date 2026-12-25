"""
The partner collections in memory behind the real repository, a partner's code entries, purchase and refund
webhooks as the partner use cases get them, and the catalogue's partner terms with a change.
"""
import asyncio
import dataclasses
import importlib
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Iterator
from unittest.mock import patch
from uuid import UUID, uuid4, uuid5

import pytest
from duality_config.catalog import InstalledConfig, Partners, Referral, ReferralPremium, Store

from adapters.adapty.models import AdaptyProfile
from model.partner import (FollowerPremiumTrial, Partner, PartnerAccount, PartnerInvite, PartnerLink,
                           PartnerLinkEntry, PartnerPayout, PartnerSale, PartnerSaleKind, PartnerTermsAcceptance,
                           SaleRevenue, TermsChannel)
from model.account import UserAccount
from model.account.account import DevicePlatform, UserDevice, UserPaymentTier
from model.referral import CodeType, ReferralCode, ReferralRecord
from model.referral.deferred_reward import DeferredReferrerReward
from model.traffic.package import PackageID
from model.traffic.package_code import package_code
from model.voucher import VoucherBatch, VoucherKey
from sdk.repository.mongo import MongoRepository
from tests.fakes.catalog import BASIC_MONTH
from tests.fakes.mongo import FakeDatabase, IndexedFakeDatabase
from usecases.api.partner.models import PartnerEventKind, PartnerTermsConsent, RecordPartnerSaleRequest
from usecases.api.subscription.adapty_purchase import CustomStorePeriod

BASE = "usecases.api.partner.base"
RECORD = "usecases.api.partner.record_sale"
# The modules that import a partner storage getter by name.
MODULES = ("usecases.api.partner.base", "usecases.api.partner.invite", "usecases.api.partner.wallet",
           "usecases.api.partner.request_payout", "usecases.api.partner.signup", "usecases.api.partner.terms",
           "usecases.api.partner.display_name", "usecases.api.partner.links", "usecases.api.admin.partners.invite",
           "usecases.api.admin.partners.payouts", "usecases.api.referral.base", "usecases.api.referral.service",
           "usecases.api.voucher.base")
# Valid addresses for USDC on Polygon (PoS): EVM addresses with the EIP-55 checksum (the examples of EIP-55).
WALLET = "0x5aAeb6053F3E94C9b9A09f33669435E7Ef1BeAed"
OTHER_WALLET = "0xfB6916095ca1df60bB79Ce92cE3Ea74c37c5d359"
# The case of the last letter changed: the EIP-55 checksum does not match.
BROKEN_WALLET = "0x5aAeb6053F3E94C9b9A09f33669435E7Ef1BeAeD"
# A valid USDT TRC-20 address, as partners set before payouts moved to Polygon: stored, never paid to.
TRC20_WALLET = "TR7NHqjeKQxGTCi8q8ZY4pL8otSzgjLj6t"
CAMPAIGN = "creator_anna"
OTHER_CAMPAIGN = "creator_boris"
NOT_A_PARTNER = "spring_sale"
NOW = datetime(2026, 11, 15, 12, 0, tzinfo=UTC)
# What one App Store purchase brought in these tests.
REVENUE = SaleRevenue(price_usd=Decimal("9.99"), proceeds_usd=Decimal("6.99"), net_revenue_usd=Decimal("5.83"))


class FakeAdaptyProfiles:
    """Adapty's server-side API as the partner use case reads it: a profile with ``total_revenue_usd``."""

    def __init__(self, total_revenue_usd: Decimal | None):
        self.total_revenue_usd = total_revenue_usd
        self.reads = 0

    async def profile(self, customer_user_id) -> AdaptyProfile | None:
        self.reads += 1
        if self.total_revenue_usd is None:
            return None
        return AdaptyProfile(app_id="app", profile_id="profile", customer_user_id=str(customer_user_id),
                             total_revenue_usd=float(self.total_revenue_usd))


@contextmanager
def partner_database(profile_revenue_usd: Decimal | None = REVENUE.price_usd,
                     indexed: bool = False) -> Iterator[FakeDatabase]:
    """
    The partner collections, the code entries and the voucher keys in one in-memory database, and an Adapty
    profile with ``profile_revenue_usd`` (by default: one purchase at REVENUE, a first paid purchase).
    ``indexed``: the collections enforce the service's unique indexes and upserts can race (IndexedFakeDatabase).
    """
    database = IndexedFakeDatabase() if indexed else FakeDatabase()
    adapty = FakeAdaptyProfiles(profile_revenue_usd)
    storages = {"partner_sale": PartnerSale, "referral_record": ReferralRecord, "partner_account": PartnerAccount,
                "voucher_key": VoucherKey, "voucher_batch": VoucherBatch, "partner": Partner,
                "partner_invite": PartnerInvite, "partner_payout": PartnerPayout, "referral_code": ReferralCode,
                "user": UserAccount,
                "partner_link": PartnerLink, "partner_link_entry": PartnerLinkEntry,
                "follower_premium_trial": FollowerPremiumTrial, "deferred_reward": DeferredReferrerReward,
                "partner_terms_acceptance": PartnerTermsAcceptance}
    with pytest.MonkeyPatch.context() as monkeypatch:
        for name, instance in storages.items():
            def storage(instance=instance) -> MongoRepository:
                return MongoRepository(gateway=database, instance=instance)
            for module in MODULES:
                if hasattr(importlib.import_module(module), f"get_{name}_storage"):
                    monkeypatch.setattr(f"{module}.get_{name}_storage", storage)
        monkeypatch.setattr(f"{RECORD}.adapty_client", lambda: adapty)
        database.adapty = adapty
        yield database


@contextmanager
def partner_terms(**changes) -> Iterator[Partners]:
    """The catalogue's partner terms with ``changes``."""
    terms = dataclasses.replace(InstalledConfig.partners(), **changes)
    with patch.object(InstalledConfig, "partners", return_value=terms):
        yield terms


def accepted_terms(channel: TermsChannel = TermsChannel.WEB, **request) -> PartnerTermsConsent:
    """The catalogue's current Partner Terms, accepted on ``channel`` (the tests' catalogue names a version)."""
    return PartnerTermsConsent(version=InstalledConfig.partners().terms_version, channel=channel, **request)


def window() -> timedelta:
    return timedelta(days=InstalledConfig.partners().attribution_window_days)


def entered_code(database: FakeDatabase, user_id: UUID, at: datetime, campaign_id: str | None = CAMPAIGN,
                 code_type: CodeType = CodeType.PROMO_CODE) -> ReferralRecord:
    """The account entered a code of ``campaign_id`` at ``at``, stored as the referral service stores it."""
    entry = ReferralRecord(referral_code_id=uuid4(), referred_id=user_id, code_type=code_type,
                           campaign_id=campaign_id, created_at=at,
                           referred_package_id=package_code(PackageID.SMALL))
    database[ReferralRecord.identity()].docs.append(entry.serialize())
    return entry


def webhook(user_id: UUID, kind: PartnerEventKind = PartnerEventKind.PURCHASE, at: datetime = NOW,
            transaction_id: str = "tx-1", revenue: SaleRevenue | None = REVENUE,
            **fields) -> RecordPartnerSaleRequest:
    """A production App Store webhook of ``kind`` for ``user_id``."""
    event_type = {PartnerEventKind.PURCHASE: "subscription_started", PartnerEventKind.RENEWAL: "subscription_renewed",
                  PartnerEventKind.REFUND: "subscription_refunded"}[kind]
    return RecordPartnerSaleRequest(**{
        "user_id": user_id, "kind": kind, "production": True, "event_id": f"evt-{uuid4().hex[:8]}",
        "event_type": event_type, "store": Store.APP_STORE.value, "vendor_product_id": BASIC_MONTH.stores.app_store,
        "transaction_id": transaction_id, "original_transaction_id": transaction_id, "occurred_at": at,
        "revenue": revenue, **fields,
    })


def stored_sales(database: FakeDatabase) -> list[PartnerSale]:
    return [PartnerSale.model_validate(doc) for doc in database[PartnerSale.identity()].docs]


def stored_accounts(database: FakeDatabase) -> list[PartnerAccount]:
    return [PartnerAccount.model_validate(doc) for doc in database[PartnerAccount.identity()].docs]


def a_sale(campaign_id: str = CAMPAIGN, kind: PartnerSaleKind = PartnerSaleKind.SALE, at: datetime = NOW,
           user_id: UUID | None = None, revenue: SaleRevenue = REVENUE, share_usd: Decimal | None = None,
           transaction_id: str | None = None, original_transaction_id: str | None = None,
           payment_number: int = 1) -> PartnerSale:
    """An entry as the record use case stores it: a first payment (of its own store purchase), its whole net
    revenue the partner's unless ``share_usd`` says otherwise."""
    transaction_id = transaction_id or uuid4().hex
    return PartnerSale(campaign_id=campaign_id, user_id=user_id or uuid4(), kind=kind, event_id="evt",
                       event_type="subscription_started", store=Store.APP_STORE.value,
                       vendor_product_id=BASIC_MONTH.stores.app_store, transaction_id=transaction_id,
                       original_transaction_id=original_transaction_id or transaction_id, revenue=revenue,
                       payment_number=payment_number, share_percent=100.0,
                       share_usd=revenue.net_revenue_usd if share_usd is None else share_usd,
                       occurred_at=at, occurred_ts=int(at.timestamp()), referral_record_id=uuid4())


def stored_partners(database: FakeDatabase) -> dict[str, Partner]:
    return {doc["campaign_id"]: Partner.model_validate(doc) for doc in database[Partner.identity()].docs}


def stored_payouts(database: FakeDatabase) -> list[PartnerPayout]:
    return [PartnerPayout.model_validate(doc) for doc in database[PartnerPayout.identity()].docs]


def stored_acceptances(database: FakeDatabase) -> list[PartnerTermsAcceptance]:
    return [PartnerTermsAcceptance.model_validate(doc) for doc in database[PartnerTermsAcceptance.identity()].docs]


def stored_codes(database: FakeDatabase) -> list[ReferralCode]:
    return [ReferralCode.model_validate(doc) for doc in database[ReferralCode.identity()].docs]


# The accounts of the tests' Telegram users: one fixed account id per Telegram id.
ACCOUNTS = UUID("6f1c3b8e-2a4d-4e5f-9a7b-0c1d2e3f4a5b")


def account_id(telegram_id: int) -> UUID:
    """The account the Telegram user ``telegram_id`` signs in as, in these tests."""
    return uuid5(ACCOUNTS, str(telegram_id))


def account(database: FakeDatabase, telegram_id: int | None = None, user_id: UUID | None = None) -> UserAccount:
    """An account stored in the users collection: ``account_id(telegram_id)`` for a Telegram user by default."""
    user = UserAccount.new(email=f"{uuid4().hex}@example.com", plain_password="x" * 16,
                           must_complete_challenge=False, is_accepted_tos=True, is_accepted_privacy_policy=True,
                           telegram_id=telegram_id)
    user.uuid = user_id or (account_id(telegram_id) if telegram_id else user.uuid)
    database[UserAccount.identity()].docs.append(user.serialize())
    return user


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


def an_account(database, tier: UserPaymentTier | None = None, devices: tuple[str, ...] = (),
               joined_on: datetime | None = None) -> UserAccount:
    """An account stored with ``tier``, the push tokens ``devices`` and, when given, the sign-up ``joined_on``."""
    user = account(database)
    if tier is not None or devices or joined_on is not None:
        stored = database["users"].docs[-1]
        user.tier = tier or user.tier
        user.devices = [UserDevice(device_id=device, platform=DevicePlatform.GOOGLE) for device in devices]
        user.joined_on = joined_on or user.joined_on
        stored.update(user.serialize())
    return user


@contextmanager
def referral_premium(**changes) -> Iterator[ReferralPremium]:
    """The catalogue's referral premium with ``changes``."""
    referral: Referral = InstalledConfig.referral()
    premium = dataclasses.replace(referral.premium, **changes)
    with patch.object(InstalledConfig, "referral", return_value=dataclasses.replace(referral, premium=premium)):
        yield premium
