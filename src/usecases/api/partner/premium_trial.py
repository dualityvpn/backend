"""
Use case: the premium trial a partner's code gives the account that enters it (docs/PARTNERS.md, "The follower's
premium trial"), and the one a person's referral code gives at the account's first VPN connection.

``partners.followerPremiumTrial`` of the catalogue names the subscription and the days;
``referral.referredPremiumDays`` the days of a referral code's, given only to an account that signed up at or after
``referral.referredJoinedFrom`` (when the catalogue names one). The period is registered with Adapty like a voucher
redemption (``register_custom_store_period``, the custom store ``voucher``, the product's custom store id), at the
trial's ``reportedPrice``; Adapty's webhook writes the tier and ends it with the period. A referrer's premium month is
such a period too (``free_period``). The voucher store is no partner's sale (``RecordPartnerSaleUseCase``) and no
purchase for a referrer's reward (``RewardReferrerUseCase``).
"""
import dataclasses
from datetime import UTC, datetime, timedelta
from enum import Enum
from typing import Awaitable, Callable, Self
from uuid import UUID

from duality_config.catalog import CatalogEntry, InstalledConfig, Partners, ReferralPremium, Store
from duality_config.catalog import FollowerPremiumTrial as PremiumTrialTerms
from pydantic import Field

from model.account import UserAccount
from model.partner import FollowerPremiumTrial, is_premium_trial_transaction, premium_trial_transaction_id
from sdk.datetimes import as_utc
from sdk.usecase import BaseUseCaseRequest, BaseUseCaseResponseData
from sdk.usecase.use_case import BaseUseCaseResponse
from usecases.api.subscription.adapty_purchase import CustomStorePeriod, register_custom_store_period
from usecases.api.voucher.products import voucher_product

from .base import BasePartnerUseCase

PeriodRegistration = Callable[[CustomStorePeriod], Awaitable[datetime]]


class PremiumTrialRefusal(str, Enum):
    """Why an account that entered a code got no premium trial."""
    NONE_IN_CATALOGUE = "none_in_catalogue"  # the catalogue gives no premium trial for the code
    NOT_A_PARTNER = "not_a_partner"  # the code is no partner's
    NO_ACCOUNT = "no_account"
    OWN_CODE = "own_code"  # the partner's own account
    SUBSCRIBED = "subscribed"  # a running subscription or lifetime access
    JOINED_BEFORE = "joined_before"  # a person's referral code: the account signed up before referredJoinedFrom
    ACCOUNT_HAD_ONE = "account_had_one"
    DEVICE_HAD_ONE = "device_had_one"  # another account was given one on a device of this account


class GivePremiumTrialRequest(BaseUseCaseRequest):
    user_id: UUID
    campaign_id: str | None = Field(default=None, description="The campaign of the promo code the account entered; "
                                                              "None: a person's referral code")


class GivePremiumTrialResponse(BaseUseCaseResponseData):
    access_until: datetime | None = Field(default=None, description="The end of the trial given; None: none given")
    refusal: PremiumTrialRefusal | None = Field(default=None, description="Why none was given")

    @classmethod
    def given(cls, access_until: datetime) -> "GivePremiumTrialResponse":
        return cls(access_until=access_until)

    @classmethod
    def refused(cls, refusal: PremiumTrialRefusal) -> "GivePremiumTrialResponse":
        return cls(refusal=refusal)


class GivePremiumTrialUseCase(BasePartnerUseCase):
    """
    Gives the account that entered a partner's code, or a person's referral code, the catalogue's premium trial:
    once per account, ever, whichever code, and not when another account was given one on a device the account has
    now (its ``devices``: push tokens the apps report). An account with a running subscription or lifetime access
    gets none (the period would overwrite or end its tier); neither does the partner's own account, nor, for a
    person's referral code, an account that signed up before the catalogue's ``referredJoinedFrom``. A refusal is an
    answer, not an error; Adapty refusing the period is an error, and the account may get the trial later.
    """

    def __init__(self, register: PeriodRegistration | None = None):
        """
        Args:
            register: how the period reaches Adapty; ``register_custom_store_period`` by default
        """
        self.register: PeriodRegistration = register or register_custom_store_period

    async def __execute__(
            self: Self,
            request: GivePremiumTrialRequest,
    ) -> BaseUseCaseResponse[GivePremiumTrialResponse]:
        terms: Partners = InstalledConfig.partners()
        trial: PremiumTrialTerms | None = self.trial_of(request)
        if trial is None:
            return self.refuse(PremiumTrialRefusal.NONE_IN_CATALOGUE)
        if request.campaign_id is not None and not terms.is_partner(request.campaign_id):
            return self.refuse(PremiumTrialRefusal.NOT_A_PARTNER)
        account: UserAccount | None = await self.find_account_of(request.user_id)
        if account is None:
            return self.refuse(PremiumTrialRefusal.NO_ACCOUNT)
        if account.tier.is_life_time or account.tier.has_active_subscription:
            return self.refuse(PremiumTrialRefusal.SUBSCRIBED)
        if request.campaign_id is None and not joined_in_time_for_referral_premium(account):
            return self.refuse(PremiumTrialRefusal.JOINED_BEFORE)
        if request.campaign_id is not None \
                and await self.is_partners_own_account(request.user_id, request.campaign_id):
            return self.refuse(PremiumTrialRefusal.OWN_CODE)
        if await self.find_premium_trial_of(request.user_id) is not None:
            return self.refuse(PremiumTrialRefusal.ACCOUNT_HAD_ONE)
        device_ids: list[str] = sorted({device.device_id for device in account.devices if device.device_id})
        if await self.find_premium_trial_on_devices(device_ids) is not None:
            return self.refuse(PremiumTrialRefusal.DEVICE_HAD_ONE)

        period: CustomStorePeriod = free_period(trial, request.user_id, premium_trial_transaction_id(request.user_id),
                                                datetime.now(UTC))
        claim = FollowerPremiumTrial(user_id=request.user_id, campaign_id=request.campaign_id,
                                     product_id=trial.product_id, transaction_id=period.transaction_id,
                                     device_ids=device_ids, granted_at=period.starts_at, access_until=period.ends_at)
        if not await self.claim_premium_trial(claim):
            # Of two at once, the other one took the account's trial, or a trial on one of its devices.
            if await self.find_premium_trial_of(request.user_id) is not None:
                return self.refuse(PremiumTrialRefusal.ACCOUNT_HAD_ONE)
            return self.refuse(PremiumTrialRefusal.DEVICE_HAD_ONE)
        try:
            access_until: datetime = await self.register(period)
        except Exception as error:
            await self.release_premium_trial(claim)
            self.logger.warning("premium trial of %s not registered (%s): released", request.user_id,
                                type(error).__name__)
            raise
        if access_until != claim.access_until:
            await self.record_premium_trial(claim.model_copy(update={"access_until": access_until}))
        self.logger.info("premium trial of %s given by %s until %s", request.user_id, request.campaign_id,
                         access_until.isoformat())
        return BaseUseCaseResponse(GivePremiumTrialResponse.given(access_until))

    @staticmethod
    def trial_of(request: GivePremiumTrialRequest) -> PremiumTrialTerms | None:
        """The trial the code gives: the partners' follower trial, or a referral code's days of it; None: none."""
        if request.campaign_id is not None:
            return InstalledConfig.partners().follower_premium_trial
        premium: ReferralPremium | None = InstalledConfig.referral().premium
        return referral_premium_period(premium.referred_premium_days) if premium is not None else None

    @staticmethod
    def refuse(refusal: PremiumTrialRefusal) -> BaseUseCaseResponse[GivePremiumTrialResponse]:
        return BaseUseCaseResponse(GivePremiumTrialResponse.refused(refusal))


async def given_premium_trial_of(transaction_id: str) -> FollowerPremiumTrial | None:
    """The premium trial Adapty knows under ``transaction_id``; None when it is none's."""
    if not is_premium_trial_transaction(transaction_id):
        return None
    return await BasePartnerUseCase.find_premium_trial_by_transaction(transaction_id)


def free_period(trial: PremiumTrialTerms, user_id: UUID, transaction_id: str,
                starts_at: datetime) -> CustomStorePeriod:
    """
    The period of ``trial`` the account is given free from ``starts_at``, in the voucher store under
    ``transaction_id``.

    Raises:
        UnknownVoucherProduct: the trial's product is no subscription of the catalogue
    """
    product: CatalogEntry = voucher_product(trial.product_id)
    return CustomStorePeriod(store=Store.VOUCHER, user_id=user_id, product=product, transaction_id=transaction_id,
                             starts_at=starts_at, ends_at=starts_at + timedelta(days=trial.days),
                             price_value=trial.reported_price, price_currency=trial.reported_currency)


def referral_premium_period(days: int) -> PremiumTrialTerms | None:
    """
    ``days`` of the premium a person's referral code gives: the subscription and reported price of
    ``partners.followerPremiumTrial``. None when the catalogue has no such trial.
    """
    trial: PremiumTrialTerms | None = InstalledConfig.partners().follower_premium_trial
    return dataclasses.replace(trial, days=days) if trial is not None else None


def joined_in_time_for_referral_premium(account: UserAccount) -> bool:
    """
    The account signed up at or after ``referral.referredJoinedFrom``, from which a person's referral code gives its
    premium; True when the catalogue names no such moment (or gives no premium). ``joined_on`` is stored naive in UTC.
    """
    premium: ReferralPremium | None = InstalledConfig.referral().premium
    if premium is None or premium.referred_joined_from is None:
        return True
    return as_utc(account.joined_on) >= premium.referred_joined_from


def premium_trial_days() -> int | None:
    """The days of the premium trial a partner's code gives; None when the catalogue gives none."""
    trial: PremiumTrialTerms | None = InstalledConfig.partners().follower_premium_trial
    return trial.days if trial is not None else None
