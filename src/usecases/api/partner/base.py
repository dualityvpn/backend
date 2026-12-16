"""Base use case of partners: the reads and writes of the partner collections and of the code entries."""
from datetime import UTC, datetime
from decimal import Decimal
from uuid import UUID

from duality_config.catalog import InstalledConfig
from pymongo.errors import DuplicateKeyError

from model.account import UserAccount
from model.partner import (USER_AGENT_MAX_LENGTH, FollowerPremiumTrial, Partner, PartnerAccount, PartnerPayout,
                           PartnerSale, PartnerSaleKind, PartnerTermsAcceptance, PayoutStatus)
from model.partner import is_linked_code, share_link, usd
from model.referral import CodeType, ReferralRecord
from model.voucher import VoucherStatus
from sdk.repository.mongo.query_builder import AndQueryUnit, QueryBuilder
from sdk.usecase.use_case import BaseUseCase
from settings import Settings
from usecases.storage.shortcuts import (get_deferred_reward_storage, get_follower_premium_trial_storage,
                                        get_partner_account_storage,
                                        get_partner_payout_storage,
                                        get_partner_sale_storage, get_partner_storage,
                                        get_partner_terms_acceptance_storage, get_referral_code_storage,
                                        get_referral_record_storage, get_user_storage, get_voucher_key_storage)

from .exceptions import PartnerNotBound, PartnerTermsNotAccepted
from .models import PartnerTermsConsent


class BasePartnerUseCase(BaseUseCase):
    """Base class of the partner use cases."""

    # ==================== Code entries ====================

    @classmethod
    def promo_entries_spec(cls) -> AndQueryUnit:
        """Entries of a promo code of a campaign: a partner's are among them."""
        spec = AndQueryUnit()
        spec.add(QueryBuilder({"code_type": CodeType.PROMO_CODE.value}))
        spec.add(QueryBuilder({"campaign_id": {"$ne": None}}))
        return spec

    @classmethod
    async def promo_entries_of(cls, user_id: UUID) -> list[ReferralRecord]:
        spec = cls.promo_entries_spec()
        spec.add(QueryBuilder({"referred_id": str(user_id)}))
        return await get_referral_record_storage().list(spec=spec)

    @classmethod
    async def promo_entries(cls) -> list[ReferralRecord]:
        return await get_referral_record_storage().list(spec=cls.promo_entries_spec())

    @classmethod
    async def promo_entries_of_campaign(cls, campaign_id: str) -> list[ReferralRecord]:
        spec = cls.promo_entries_spec()
        spec.add(QueryBuilder({"campaign_id": campaign_id}))
        return await get_referral_record_storage().list(spec=spec)

    # ==================== Codes ====================

    @classmethod
    async def campaign_code(cls, campaign_id: str) -> str | None:
        """The campaign's first promo code: the one a partner who signed up got. None when it has none."""
        spec = AndQueryUnit()
        spec.add(QueryBuilder({"code_type": CodeType.PROMO_CODE.value}))
        spec.add(QueryBuilder({"campaign_id": campaign_id}))
        codes = await get_referral_code_storage().list(spec=spec, sort=[("created_at", 1)])
        return codes[0].code if codes else None

    @classmethod
    async def partner_of_code(cls, code: str) -> Partner | None:
        """
        The partner whose promo code ``code`` is (any case); None for text of no code's form, an unknown code, a
        code that is no promo code of a partner campaign, and a campaign that has no partner.
        """
        if not is_linked_code(code):
            return None
        spec = AndQueryUnit()
        spec.add(QueryBuilder({"code": code.upper()}))
        spec.add(QueryBuilder({"code_type": CodeType.PROMO_CODE.value}))
        found = await get_referral_code_storage().get_single(spec=spec)
        if found is None or not found.campaign_id \
                or not found.campaign_id.startswith(InstalledConfig.partners().campaign_prefix):
            return None
        return await cls.find_partner(found.campaign_id)

    @classmethod
    def share_link_of(cls, code: str | None) -> str | None:
        """The site's /r/<code> page of a partner's code; None without a code."""
        return share_link(str(Settings.TELEGRAM_SITE_URL), code) if code else None

    # ==================== Vouchers and premium trials ====================

    @classmethod
    async def count_redeemed_vouchers(cls, user_id: UUID) -> int:
        """Voucher keys the account redeemed: each is in its Adapty revenue at the catalogue's nominal price."""
        spec = AndQueryUnit()
        spec.add(QueryBuilder({"redeemed_by": str(user_id)}))
        spec.add(QueryBuilder({"status": VoucherStatus.REDEEMED.value}))
        return await get_voucher_key_storage().count(spec=spec)

    @classmethod
    async def unpaid_revenue_usd(cls, user_id: UUID) -> Decimal:
        """
        What the account's Adapty revenue holds that nobody paid: the nominal price of its voucher redemptions, of
        its premium trial and of the premium months its referrals gave it (``reportedPrice`` of the catalogue's
        ``voucher`` and ``partners.followerPremiumTrial``).
        """
        revenue = usd(InstalledConfig.voucher().reported_price) * await cls.count_redeemed_vouchers(user_id)
        trial = InstalledConfig.partners().follower_premium_trial
        if trial is not None:
            free_periods = await cls.count_referrer_premium_given(user_id)
            if await cls.find_premium_trial_of(user_id) is not None:
                free_periods += 1
            revenue += usd(trial.reported_price) * free_periods
        return revenue

    @classmethod
    async def count_referrer_premium_given(cls, user_id: UUID) -> int:
        """The premium months the account was given as a referrer (registered with Adapty at the trial's price)."""
        spec = AndQueryUnit()
        spec.add(QueryBuilder({"referrer_id": str(user_id)}))
        spec.add(QueryBuilder({"transaction_id": {"$gt": ""}}))
        return await get_deferred_reward_storage().count(spec=spec)

    @classmethod
    async def find_premium_trial_of(cls, user_id: UUID) -> FollowerPremiumTrial | None:
        return await get_follower_premium_trial_storage().get_single(spec=QueryBuilder({"user_id": str(user_id)}))

    @classmethod
    async def find_premium_trial_by_transaction(cls, transaction_id: str) -> FollowerPremiumTrial | None:
        return await get_follower_premium_trial_storage().get_single(
            spec=QueryBuilder({"transaction_id": transaction_id}))

    @classmethod
    async def find_premium_trial_on_devices(cls, device_ids: list[str]) -> FollowerPremiumTrial | None:
        """A premium trial given to an account that had one of ``device_ids`` then; None for none."""
        if not device_ids:
            return None
        return await get_follower_premium_trial_storage().get_single(
            spec=QueryBuilder({"device_ids": {"$in": device_ids}}))

    @classmethod
    async def claim_premium_trial(cls, trial: FollowerPremiumTrial) -> bool:
        """Store ``trial`` unless the account has one: of two at once, the unique index on ``user_id`` keeps one."""
        try:
            await get_follower_premium_trial_storage().create(trial)
        except DuplicateKeyError:
            return False
        return True

    @classmethod
    async def release_premium_trial(cls, trial: FollowerPremiumTrial) -> None:
        """Remove a claim whose period Adapty did not register: the account may get it later."""
        await get_follower_premium_trial_storage().delete(spec=QueryBuilder({"transaction_id": trial.transaction_id}))

    @classmethod
    async def record_premium_trial(cls, trial: FollowerPremiumTrial) -> None:
        """Replace the stored trial of ``trial.transaction_id`` (its end as Adapty reported it)."""
        await get_follower_premium_trial_storage().update(
            item=trial, spec=QueryBuilder({"transaction_id": trial.transaction_id}), upsert=False)

    # ==================== Accounts ====================

    @classmethod
    async def find_account(cls, user_id: UUID) -> PartnerAccount | None:
        return await get_partner_account_storage().get_single(spec=QueryBuilder({"user_id": str(user_id)}))

    @classmethod
    async def decide_once(cls, account: PartnerAccount) -> PartnerAccount:
        """
        Store ``account`` unless the account is decided already; the stored decision. ``$setOnInsert`` with upsert:
        of two first payments at once, the unique index keeps one.
        """
        spec = QueryBuilder({"user_id": str(account.user_id)})
        try:
            await get_partner_account_storage().update(item=account, spec=spec, upsert=True,
                                                       custom_update_set={"$setOnInsert": account.serialize()})
        except DuplicateKeyError:
            pass
        return await get_partner_account_storage().get_single(spec=spec)

    # ==================== Sales ====================

    @classmethod
    def by_transaction(cls, transaction_id: str, kind: PartnerSaleKind) -> AndQueryUnit:
        spec = AndQueryUnit()
        spec.add(QueryBuilder({"transaction_id": transaction_id}))
        spec.add(QueryBuilder({"kind": kind.value}))
        return spec

    @classmethod
    async def find_sale(cls, transaction_id: str, kind: PartnerSaleKind) -> PartnerSale | None:
        return await get_partner_sale_storage().get_single(spec=cls.by_transaction(transaction_id, kind))

    @classmethod
    async def count_sales_of(cls, user_id: UUID, campaign_id: str) -> int:
        """The numbered payments of the account recorded for the campaign (one without net revenue has none)."""
        spec = AndQueryUnit()
        spec.add(QueryBuilder({"user_id": str(user_id)}))
        spec.add(QueryBuilder({"campaign_id": campaign_id}))
        spec.add(QueryBuilder({"kind": PartnerSaleKind.SALE.value}))
        spec.add(QueryBuilder({"payment_number": {"$gt": 0}}))
        return await get_partner_sale_storage().count(spec=spec)

    @classmethod
    async def insert_once(cls, sale: PartnerSale) -> PartnerSale | None:
        """
        Insert ``sale`` unless its transaction has an entry of its kind; the stored entry. ``$setOnInsert`` with
        upsert: a retried webhook records nothing more. None when a concurrent payment of the account took the
        same payment number (the unique index refused it): the webhook is to be replayed.
        """
        spec = cls.by_transaction(sale.transaction_id, sale.kind)
        try:
            await get_partner_sale_storage().update(item=sale, spec=spec, upsert=True,
                                                    custom_update_set={"$setOnInsert": sale.serialize()})
        except DuplicateKeyError:
            pass
        return await get_partner_sale_storage().get_single(spec=spec)

    @classmethod
    async def sales_between(cls, start_ts: int, end_ts: int) -> list[PartnerSale]:
        """Sales and refunds that occurred in [start_ts, end_ts), Unix time."""
        spec = AndQueryUnit()
        spec.add(QueryBuilder({"occurred_ts": {"$gte": start_ts}}))
        spec.add(QueryBuilder({"occurred_ts": {"$lt": end_ts}}))
        return await get_partner_sale_storage().list(spec=spec, sort=[("occurred_ts", 1)])

    @classmethod
    async def sales_of_campaign(cls, campaign_id: str) -> list[PartnerSale]:
        """Every sale and refund of the campaign."""
        return await get_partner_sale_storage().list(spec=QueryBuilder({"campaign_id": campaign_id}),
                                                     sort=[("occurred_ts", 1)])

    # ==================== Partners ====================

    @classmethod
    async def partners(cls) -> list[Partner]:
        return await get_partner_storage().list()

    @classmethod
    async def find_partner(cls, campaign_id: str) -> Partner | None:
        return await get_partner_storage().get_single(spec=QueryBuilder({"campaign_id": campaign_id}))

    @classmethod
    async def find_partner_by_account(cls, user_id: UUID) -> Partner | None:
        return await get_partner_storage().get_single(spec=QueryBuilder({"user_id": str(user_id)}))

    @classmethod
    async def find_partner_by_telegram(cls, telegram_id: int) -> Partner | None:
        return await get_partner_storage().get_single(spec=QueryBuilder({"telegram_id": telegram_id}))

    @classmethod
    async def find_account_of(cls, user_id: UUID) -> UserAccount | None:
        return await get_user_storage().get_single(spec=QueryBuilder({"uuid": str(user_id)}))

    @classmethod
    async def find_partner_of(cls, user_id: UUID) -> Partner | None:
        """
        The partner the account is: the campaign of the account, or else the campaign bound to the account's
        Telegram id before partners were accounts, which the account claims now (one write, while it has no
        account: of two claims at once one writes, the other reads it). None when the account is no partner.
        """
        partner = await cls.find_partner_by_account(user_id)
        if partner is not None:
            return partner
        account = await cls.find_account_of(user_id)
        if account is None or not account.telegram_id:
            return None
        spec = AndQueryUnit()
        spec.add(QueryBuilder({"telegram_id": account.telegram_id}))
        spec.add(QueryBuilder({"user_id": None}))
        claimed = await get_partner_storage().update_matching(spec=spec,
                                                              custom_update_set={"$set": {"user_id": str(user_id)}})
        return claimed or await cls.find_partner_by_account(user_id)

    @classmethod
    async def is_partners_own_account(cls, user_id: UUID, campaign_id: str) -> bool:
        """
        The account is the campaign's partner's own: it is the partner's account, or its Telegram login is the
        partner's Telegram account (an app account signed in with the partner's Telegram).
        """
        partner = await cls.find_partner(campaign_id)
        if partner is None:
            return False
        if partner.user_id == user_id:
            return True
        if partner.telegram_id is None:
            return False
        account = await cls.find_account_of(user_id)
        return account is not None and account.telegram_id == partner.telegram_id

    @classmethod
    async def partner_of(cls, user_id: UUID) -> Partner:
        """The partner the account is. PartnerNotBound when it is none."""
        partner = await cls.find_partner_of(user_id)
        if partner is None:
            raise PartnerNotBound()
        return partner

    # ==================== Partner Terms ====================

    @classmethod
    def require_current_terms(cls, consent: PartnerTermsConsent | None) -> None:
        """
        ``consent`` accepts the catalogue's current Partner Terms version. PartnerTermsNotAccepted when it does not;
        nothing is required when the catalogue names no version.
        """
        current = InstalledConfig.partners().terms_version
        if current is not None and (consent is None or consent.version != current):
            raise PartnerTermsNotAccepted(data={"terms_version": current})

    @classmethod
    async def has_accepted_terms(cls, user_id: UUID | None, version: str | None) -> bool:
        """The account accepted ``version`` of the Partner Terms; True when no version is asked."""
        if version is None:
            return True
        if user_id is None:
            return False
        spec = AndQueryUnit()
        spec.add(QueryBuilder({"user_id": str(user_id)}))
        spec.add(QueryBuilder({"terms_version": version}))
        return await get_partner_terms_acceptance_storage().count(spec=spec) > 0

    @classmethod
    async def record_terms_acceptance(cls, user_id: UUID, campaign_id: str,
                                      consent: PartnerTermsConsent) -> PartnerTermsAcceptance:
        """Append the account's acceptance of ``consent.version``: one entry per acceptance, never changed."""
        acceptance = PartnerTermsAcceptance(
            user_id=user_id, campaign_id=campaign_id, terms_version=consent.version, accepted_at=datetime.now(UTC),
            channel=consent.channel, client_ip=consent.client_ip,
            user_agent=consent.user_agent[:USER_AGENT_MAX_LENGTH] if consent.user_agent else None)
        await get_partner_terms_acceptance_storage().create(acceptance)
        return acceptance

    # ==================== Payouts ====================

    @classmethod
    async def payouts_of(cls, campaign_id: str) -> list[PartnerPayout]:
        return await get_partner_payout_storage().list(spec=QueryBuilder({"campaign_id": campaign_id}),
                                                       sort=[("requested_ts", 1)])

    @classmethod
    async def open_payouts(cls) -> list[PartnerPayout]:
        return await get_partner_payout_storage().list(
            spec=QueryBuilder({"status": PayoutStatus.REQUESTED.value}), sort=[("requested_ts", 1)])
