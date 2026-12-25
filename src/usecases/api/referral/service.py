import secrets
import logging
from uuid import UUID
from datetime import datetime, UTC, timedelta
from duality_config.catalog import InstalledConfig
from typing import Optional, List
from model.referral import CODE_ALPHABET, ReferralCode, ReferralRecord, ReferralStatus, ReferralRewards, ReferralCodeState, CodeType, CampaignUsage
from model.referral.deferred_reward import DeferredRewardStatus, DeferredReferrerReward, referrer_reward_transaction_id
from model.voucher import normalized_voucher_key
from model.account.account import ProfileTier, UserAccount
from usecases.storage.shortcuts import get_user_storage, get_deferred_reward_storage
from sdk.repository.mongo.query_builder import AndQueryUnit, QueryBuilder
from interfaces import UserTrafficInterface
from model.traffic import DataPackage, PackageID
from model.traffic.catalogue import package_factory
from model.traffic.package_code import UnknownPackageCode, package_code, package_of_code
from settings import Settings
from usecases.api.auth.base import BaseAuthUseCase
from adapters.telegram.alert import alert
from usecases.api.partner.base import BasePartnerUseCase
from usecases.api.partner.follower_attribute import request_follower_attribute_sync
from usecases.api.partner.premium_trial import (GivePremiumTrialRequest, GivePremiumTrialUseCase, PeriodRegistration,
                                                PremiumTrialRefusal, free_period, referral_premium_period)
from usecases.api.subscription.adapty_purchase import CustomStorePeriod, register_custom_store_period
from .base import BaseReferralUseCase
from .exceptions import (
    ApplicationError,
    MaxActiveCodesExceeded,
    UniqueCodeGenerationFailed,
    PromoCodeAlreadyExists,
    PromoCodeHasVoucherForm,
    ReferralCodeRequired,
    InvalidReferralCode,
    SelfReferralNotAllowed,
    ReferralCodeExpiredOrLimitReached,
    UserAlreadyReferred,
    CampaignAlreadyUsed,
    RewardUnavailableForUnlimitedTraffic,
    RewardUnavailableWhileSubscribed,
)


PREMIUM_TRIAL_NOT_GIVEN_ALERT = "PREMIUM_TRIAL_NOT_GIVEN"
CONNECTION_REWARD_FAILED_ALERT = "REFERRAL_CONNECTION_REWARD_FAILED"
OWN_ACCOUNT_ENTRY_ALERT = "REFERRAL_OWN_ACCOUNT_ENTRY"
# The refusals of a referral code's premium trial that give the code's package instead: the account holds a
# subscription (the period would overwrite its tier), signed up before the catalogue's ``referredJoinedFrom``, or the
# catalogue gives no premium for a referral code.
PACKAGE_INSTEAD_OF_TRIAL = (PremiumTrialRefusal.SUBSCRIBED, PremiumTrialRefusal.JOINED_BEFORE,
                            PremiumTrialRefusal.NONE_IN_CATALOGUE)


class ReferralService(BaseReferralUseCase):
    """Service for managing user referral program"""

    def __init__(self, register: PeriodRegistration | None = None):
        """
        Args:
            register: how a premium period reaches Adapty; ``register_custom_store_period`` by default
        """
        self.rewards_config = ReferralRewards()
        self.register: PeriodRegistration = register or register_custom_store_period

    def generate_referral_code(self, length: int = 8) -> str:
        """Generate a unique referral code"""
        return ''.join(secrets.choice(CODE_ALPHABET) for _ in range(length))

    async def get_referral_record_by_referred_id(self, user_id: UUID) -> ReferralRecord | None:
        """Check if user was referred and return the referral code"""
        referral_record = await self.find_referral_record_by_referred_user(
            user_id,
            code_type=CodeType.USER_REFERRAL
        )

        if not referral_record:
            return None

        if referral_record.status in [ReferralStatus.COMPLETED, ReferralStatus.INVALID, ReferralStatus.EXPIRED]:
            return None

        return referral_record

    async def update_refferal_record(self, referral_record: ReferralRecord) -> None:
        """Update a referral record"""
        await self.update_referral_record(referral_record)

    async def create_referral_code(self, user_id: UUID) -> ReferralCode:
        """Create a new referral code for a user"""
        user_storage = get_user_storage()
        spec = AndQueryUnit()
        spec.add(QueryBuilder({"uuid": str(user_id)}))
        user = await user_storage.get_single(spec=spec)

        # Check the number of active (pending) referral codes
        active_codes_count = await self.get_active_codes_count(user_id)

        if active_codes_count >= self.rewards_config.max_active_codes_per_user:
            raise MaxActiveCodesExceeded(active_codes_count, self.rewards_config.max_active_codes_per_user)

        # Generate unique code
        max_attempts = 10
        for _ in range(max_attempts):
            code = self.generate_referral_code()

            # Check if code already exists
            if not await self.find_referral_code_by_code(code):
                is_subscription = user.tier.tier == ProfileTier.SUBSCRIPTION
                referrer_package_id = None if is_subscription else self.rewards_config.referrer_package_id

                # Code is unique, create it
                referral_code = ReferralCode(
                    code=code,
                    referrer_id=user_id,
                    code_type=CodeType.USER_REFERRAL,
                    referrer_package_id=referrer_package_id,
                    referred_package_id=self.rewards_config.referred_package_id,
                    expires_at=datetime.now(UTC) + timedelta(days=self.rewards_config.code_expiry_days),
                    max_uses=1,  # Single use per code
                    state=ReferralCodeState.ACTIVE
                )

                await BaseReferralUseCase.create_referral_code(referral_code)
                self.logger.info(f"Created referral code for user {user_id}. Active codes: {active_codes_count + 1}")
                return referral_code

        raise UniqueCodeGenerationFailed()

    async def create_promo_code(
        self,
        code: str,
        campaign_id: str,
        referred_package_id: PackageID,
        max_uses: int = 1000,
        expires_at: Optional[datetime] = None
    ) -> ReferralCode:
        """Create a new promo code for marketing campaigns"""
        if normalized_voucher_key(code) is not None:
            raise PromoCodeHasVoucherForm(code)
        # Check if code already exists
        existing_code = await self.find_referral_code_by_code(code.upper())
        if existing_code:
            raise PromoCodeAlreadyExists(code)

        # Create promo code with system user
        system_user_id = UUID(Settings.SYSTEM_USER_UUID)

        promo_code = ReferralCode(
            code=code.upper(),
            referrer_id=system_user_id,
            code_type=CodeType.PROMO_CODE,
            campaign_id=campaign_id,
            referrer_package_id=None,  # No referrer reward for promo codes
            referred_package_id=referred_package_id,
            expires_at=expires_at,
            max_uses=max_uses,
            state=ReferralCodeState.ACTIVE
        )

        await BaseReferralUseCase.create_referral_code(promo_code)
        self.logger.info(f"Created promo code {code} for campaign {campaign_id} with {max_uses} uses")
        return promo_code

    async def cleanup_expired_codes(self, user_id: Optional[UUID] = None) -> int:
        """Clean up expired referral codes and return count of cleaned codes"""
        expired_codes = await self.get_expired_codes(user_id)

        # Mark as expired
        for code in expired_codes:
            code.mark_as_expired()
            await self.update_referral_code(code)

        self.logger.info(f"Cleaned up {len(expired_codes)} expired referral codes")
        return len(expired_codes)

    async def get_referral_code_by_code(self, code: str) -> Optional[ReferralCode]:
        """Get referral code by code string (case insensitive)"""
        return await self.find_referral_code_by_code(code.upper())

    async def validate_referral_code(
        self,
        code: Optional[str] = None,
        referrer_user_id: Optional[UUID] = None,
        referred_user_id: UUID = None,
        auto_create_code: bool = False
    ) -> ReferralCode:
        """
        Validate a referral code for a user.
        Accepts either code string or referrer user ID.

        Args:
            code: Referral code string (e.g., "ABC123")
            referrer_user_id: UUID of the user who created the referral code
            referred_user_id: UUID of the user applying/using the referral
            auto_create_code: If True, auto-create code if referrer has none

        Returns:
            ReferralCode if valid

        Raises:
            ReferralCodeRequired: If neither code nor referrer_user_id provided
            ApplicationError: If both parameters provided
            ReferrerUserNotFound: If referrer user doesn't exist
            NoActiveReferralCode: If referrer has no code and auto_create_code=False
            InvalidReferralCode: If code not found
            SelfReferralNotAllowed: If user tries to use their own code, or the code of a referrer whose account
                is the same person's (``is_referrers_own_account``)
            ReferralCodeExpiredOrLimitReached: If code expired or limit reached
            UserAlreadyReferred: If user already referred
            CampaignAlreadyUsed: If user already used campaign
        """
        # Step 1: Validate input parameters
        self.validate_referral_input(code=code, referrer_user_id=referrer_user_id)

        # Step 2: Resolve to code string
        code_string = await self.resolve_referral_code_string(
            code=code,
            referrer_user_id=referrer_user_id,
            auto_create=auto_create_code
        )

        # Step 3: Get referral code object
        referral_code = await self.get_referral_code_by_code(code_string)
        if not referral_code:
            raise InvalidReferralCode()

        # Step 4: Check specific conditions for better error messages
        if referral_code.is_user_referral() and referral_code.referrer_id == referred_user_id:
            raise SelfReferralNotAllowed()

        if not referral_code.is_valid():
            raise ReferralCodeExpiredOrLimitReached()

        # Step 5: For user referrals - check if user has already been referred by someone
        if referral_code.is_user_referral():
            existing_record = await self.find_referral_record_by_referred_user(
                referred_user_id,
                code_type=CodeType.USER_REFERRAL
            )
            if existing_record:
                raise UserAlreadyReferred()
            if await self.is_referrers_own_account(referral_code.referrer_id, referred_user_id):
                self.logger.info("referral code of %s refused for %s: the referrer's own account",
                                 referral_code.referrer_id, referred_user_id)
                raise SelfReferralNotAllowed()

        # Step 6: For promo codes - check if user has already used this campaign
        elif referral_code.is_promo_code():
            if referral_code.campaign_id:
                existing_usage = await self.find_campaign_usage(
                    referred_user_id,
                    referral_code.campaign_id
                )
                if existing_usage:
                    raise CampaignAlreadyUsed(referral_code.campaign_id)

        return referral_code

    @staticmethod
    def validate_referral_input(
        code: Optional[str] = None,
        referrer_user_id: Optional[UUID] = None
    ) -> None:
        """
        Validate that exactly one of code or referrer_user_id is provided.

        Raises:
            ReferralCodeRequired: If neither parameter provided
            ApplicationError: If both parameters provided
        """
        if not code and not referrer_user_id:
            raise ReferralCodeRequired()

        if code and referrer_user_id:
            from sdk.usecase import ApplicationError
            raise ApplicationError(
                status=400,
                message="Cannot provide both referral_code and referrer_user_id"
            )

    async def get_or_create_user_referral_code(self, user_id: UUID) -> ReferralCode:
        """
        Get user's active referral code, or create one if they don't have any.

        Args:
            user_id: UUID of the user

        Returns:
            ReferralCode object

        Raises:
            MaxActiveCodesExceeded: If user already has maximum active codes
        """
        referral_code = await self.get_user_referral_code(user_id)

        if not referral_code:
            self.logger.info(f"User {user_id} has no active referral code, creating one automatically")
            referral_code = await self.create_referral_code(user_id)

        return referral_code

    async def resolve_referral_code_string(
        self,
        code: Optional[str] = None,
        referrer_user_id: Optional[UUID] = None,
        auto_create: bool = False
    ) -> str:
        """
        Resolve referral code string from either code or referrer user ID.

        Args:
            code: Referral code string (e.g., "ABC123")
            referrer_user_id: UUID of the referrer
            auto_create: If True, create code if referrer has none

        Returns:
            Referral code string

        Raises:
            ReferrerUserNotFound: If referrer user doesn't exist
            NoActiveReferralCode: If referrer has no code and auto_create=False
        """
        from .exceptions import ReferrerUserNotFound, NoActiveReferralCode

        # If code provided, return it as-is
        if code:
            return code

        # Referrer user ID provided, resolve to code
        # Check if referrer user exists using existing pattern
        referrer_user = await BaseAuthUseCase.find_user_by_uuid(referrer_user_id)

        if not referrer_user:
            raise ReferrerUserNotFound()

        # Get or create referrer's code
        if auto_create:
            referral_code = await self.get_or_create_user_referral_code(referrer_user_id)
        else:
            referral_code = await self.get_user_referral_code(referrer_user_id)
            if not referral_code:
                raise NoActiveReferralCode(referrer_user_id)

        return referral_code.code

    async def process_referral(self, referral_code: ReferralCode, referred_user_id: UUID) -> ReferralRecord:
        """Process a successful referral and create record with package-based rewards

        Raises:
            ReferralCodeExpiredOrLimitReached: the code had no use left at the moment of the
                write (a concurrent application took the last one).
        """
        taken = await self.take_referral_code_use(referral_code.uuid)
        if taken is None:
            raise ReferralCodeExpiredOrLimitReached()
        referral_code.current_uses = taken.current_uses
        referral_code.state = taken.state
        referral_code.is_active = taken.is_active

        # Create referral record with package-based rewards from the code
        referral_record = ReferralRecord(
            referral_code_id=referral_code.uuid,
            referrer_id=referral_code.referrer_id,
            referred_id=referred_user_id,
            code_type=referral_code.code_type,
            campaign_id=referral_code.campaign_id,
            status=ReferralStatus.PENDING,
            referrer_package_id=referral_code.referrer_package_id,
            referred_package_id=referral_code.referred_package_id
        )

        # Save to storage
        await self.create_referral_record(referral_record)

        # For promo codes, track campaign usage
        if referral_code.is_promo_code() and referral_code.campaign_id:
            campaign_usage = CampaignUsage(
                user_id=referred_user_id,
                campaign_id=referral_code.campaign_id,
                referral_code_used=referral_code.code
            )
            await self.create_campaign_usage(campaign_usage)
            if InstalledConfig.partners().is_partner(referral_code.campaign_id):
                # A partner's code: the account may hold the follower discount now (docs/PARTNERS.md).
                await request_follower_attribute_sync(referred_user_id)

        self.logger.info(f"Processed {referral_code.code_type.value}: {referral_code.referrer_id} -> {referred_user_id}, "
                        f"referrer package: {referral_code.referrer_package_id}, "
                        f"referred package: {referral_code.referred_package_id.name}")
        return referral_record

    async def has_unlimited_traffic(self, user_id: UUID) -> bool:
        """
        Check if the user currently has unlimited traffic.
        Unlimited traffic comes with an active SUBSCRIPTION or a LIFETIME tier;
        such users have no UserLimit entry, so applying a traffic package
        would replace their unlimited status with the package limit.
        """
        user_storage = get_user_storage()
        spec = AndQueryUnit()
        spec.add(QueryBuilder({"uuid": str(user_id)}))
        user = await user_storage.get_single(spec=spec)
        if not user:
            return False
        if user.tier.tier not in (ProfileTier.SUBSCRIPTION, ProfileTier.LIFETIME):
            return False
        return not user.tier.limited_traffic

    async def grant_traffic_reward(self, user_id: UUID, reward: PackageID) -> bool:
        """
        Apply a traffic package reward to the user.
        Returns False without applying if the user has unlimited traffic,
        so the reward never downgrades an unlimited tariff to the package size.
        """
        if await self.has_unlimited_traffic(user_id):
            self.logger.info(
                f"Skipping traffic reward {reward.name} for user {user_id}: unlimited traffic is active"
            )
            return False

        package: DataPackage = package_factory(reward)
        traffic = UserTrafficInterface(user_id=user_id)
        await traffic.add_package(package, as_new=False)
        return True

    async def reward_code_entry(self, referral_code: ReferralCode,
                                referral_record: ReferralRecord) -> Optional[datetime]:
        """
        What entering the code gives at once. A promo code: its rewards (``distribute_rewards``), and the record is
        marked rewarded. A person's referral code: nothing yet. The account's reward waits for its first VPN
        connection (``reward_first_connection``), and the referrer's for the account's first paid purchase
        (``RewardReferrerUseCase``): it is stored now, awaiting that payment.

        Returns:
            The end of the premium trial given now; None when none was.
        """
        if referral_code.is_user_referral():
            await self.store_awaiting_reward(referral_record)
            return None
        premium_until = await self.distribute_rewards(
            referral_record.referred_id,
            referral_code.referrer_id,
            referral_record.referred_package_id,
            referral_code.referrer_package_id,
            campaign_id=referral_record.campaign_id,
        )
        referral_record.mark_reward_granted()
        await self.update_refferal_record(referral_record)
        return premium_until

    async def distribute_rewards(
            self,
            referred_id: UUID,
            referrer_id: UUID,
            referred_reward: PackageID,
            referrer_reward: Optional[PackageID] = None,
            campaign_id: Optional[str] = None,
    ) -> Optional[datetime]:
        """
        Distribute the rewards of a promo code entry, skipping traffic packages for users with unlimited traffic.
        A partner's code (``campaign_id`` of a partner) gives the referred account the follower premium trial
        when it may have it (``GivePremiumTrialUseCase``), and its package otherwise.

        Returns:
            The end of the premium trial given; None when none was.
        """
        premium_until = await self.give_premium_trial(referred_id, campaign_id) if campaign_id else None
        if premium_until is None:
            await self.grant_traffic_reward(referred_id, referred_reward)

        if referrer_reward is not None:
            await self.grant_traffic_reward(referrer_id, referrer_reward)
        return premium_until

    async def give_premium_trial(self, user_id: UUID, campaign_id: str) -> Optional[datetime]:
        """
        The follower premium trial of a partner's code, when the account may have it: its end, else None.
        A failure is alerted and gives None (the code's package is given instead): the code is taken already.
        """
        response = await GivePremiumTrialUseCase(register=self.register).execute(
            GivePremiumTrialRequest(user_id=user_id, campaign_id=campaign_id))
        if response.has_errors():
            await alert(self.logger, PREMIUM_TRIAL_NOT_GIVEN_ALERT, "a partner's code gave its package instead",
                        user_id=user_id, campaign=campaign_id, error=type(response.get_error()).__name__)
            return None
        return response.value.access_until

    # ==================== A person's referral code ====================

    async def reward_first_connection(self, user_id: UUID) -> None:
        """
        The reward of the person's referral code the account entered, at its first VPN connection after it (a
        config served): the catalogue's premium trial (``GivePremiumTrialUseCase``: once per account and device), or
        the code's package when the account holds a subscription, signed up before the catalogue's
        ``referredJoinedFrom``, or the catalogue gives no premium. Nothing when
        another account had the trial on one of its devices, and nothing to anybody when the account is the
        referrer's own (``refuse_own_account_entry``). Taken once: Adapty refusing the trial is alerted and leaves
        the reward to the next connection.

        Never raises: it runs while a config is served, so a failure is alerted, the reward is left to the next
        connection, and the config still goes out.
        """
        try:
            await self.give_connection_reward(user_id)
        except Exception as error:
            await alert(self.logger, CONNECTION_REWARD_FAILED_ALERT, "a referral code's reward failed at a "
                        "connection", user=user_id, error=type(error).__name__)

    async def give_connection_reward(self, user_id: UUID) -> None:
        """``reward_first_connection``'s reward; a failure after the reward was taken releases it and raises."""
        record: ReferralRecord | None = await self.take_connection_reward(user_id)
        if record is None:
            return
        try:
            if await self.is_referrers_own_account(record.referrer_id, user_id):
                await self.refuse_own_account_entry(record.uuid, user_id)
                return
            response = await GivePremiumTrialUseCase(register=self.register).execute(
                GivePremiumTrialRequest(user_id=user_id))
            if response.has_errors():
                await self.release_connection_reward(record)
                await alert(self.logger, PREMIUM_TRIAL_NOT_GIVEN_ALERT, "a referral code's trial waits for the next "
                            "connection", record=record.uuid, error=type(response.get_error()).__name__)
                return
            if response.value.refusal in PACKAGE_INSTEAD_OF_TRIAL:
                await self.grant_traffic_reward(user_id, record.referred_package_id)
        except Exception:
            await self.release_connection_reward(record)
            raise

    async def is_referrers_own_account(self, referrer_id: UUID, referred_id: UUID) -> bool:
        """
        The account that entered a person's referral code is the referrer's own: a second account of the same
        person (``UserAccount.is_same_person_as``: a shared device or one mailbox owner). False when either account
        is gone.
        """
        referrer: UserAccount | None = await BasePartnerUseCase.find_account_of(referrer_id)
        referred: UserAccount | None = await BasePartnerUseCase.find_account_of(referred_id)
        return referrer is not None and referred is not None and referred.is_same_person_as(referrer)

    async def refuse_own_account_entry(self, record_id: UUID, referred_id: UUID) -> None:
        """
        A person's referral code the referrer's own account entered gives nobody anything: the entry is invalid
        (no connection takes its reward again) and the referrer's reward awaiting the account's payment is refused
        (no payment earns it). Alerted with the ids only.
        """
        await self.invalidate_referral_record(record_id)
        reward: DeferredReferrerReward | None = await self.find_awaiting_reward(referred_id)
        if reward is not None:
            await self.settle_reward(reward, DeferredRewardStatus.AWAITING_PAYMENT, reward.model_copy(update={
                "status": DeferredRewardStatus.REFUSED}), ("status",))
        await alert(self.logger, OWN_ACCOUNT_ENTRY_ALERT, "a referral code entered from the referrer's own account "
                    "gave nothing", record=record_id, user=referred_id)

    async def store_awaiting_reward(self, referral_record: ReferralRecord) -> DeferredReferrerReward:
        """
        Store the referrer's reward of a person's referral code entry, awaiting the referred account's first paid
        purchase: ``referral.referrerPremiumDays`` of premium, or the code's package when the catalogue gives none.
        """
        premium = InstalledConfig.referral().premium
        package_id: PackageID = referral_record.referrer_package_id or self.rewards_config.referrer_package_id
        reward = DeferredReferrerReward(
            referrer_id=referral_record.referrer_id,
            referred_id=referral_record.referred_id,
            referral_record_id=referral_record.uuid,
            reward_package_id=package_code(package_id),
            premium_days=premium.referrer_premium_days if premium is not None else None,
            status=DeferredRewardStatus.AWAITING_PAYMENT,
        )
        await get_deferred_reward_storage().create(reward)
        return reward

    async def give_referrer_reward(self, reward: DeferredReferrerReward) -> DeferredReferrerReward:
        """
        Give a referrer's earned (PENDING) reward: its days of premium, registered with Adapty like the premium
        trial (``free_period``) under the reward's own transaction id, or its package for a reward of none. Claimed
        in one step, so two at once give it once; released when Adapty refuses it.

        Returns:
            The reward as claimed.

        Raises:
            RewardUnavailableWhileSubscribed: the referrer holds a subscription or lifetime access (a period would
                overwrite the tier); the reward stays pending, to be claimed when it ends
            RewardUnavailableForUnlimitedTraffic: a package reward while the referrer's traffic is unlimited
            ApplicationError: the reward is not pending (claimed already), or Adapty refused the period
        """
        trial = referral_premium_period(reward.premium_days) if reward.premium_days is not None else None
        if trial is None:
            return await self.claim_package_reward(reward)
        account = await BasePartnerUseCase.find_account_of(reward.referrer_id)
        if account is None or account.tier.is_life_time or account.tier.has_active_subscription:
            raise RewardUnavailableWhileSubscribed()
        period: CustomStorePeriod = free_period(trial, reward.referrer_id,
                                                referrer_reward_transaction_id(reward.uuid), datetime.now(UTC))
        claimed = await self.settle_reward(reward, DeferredRewardStatus.PENDING, reward.model_copy(update={
            "status": DeferredRewardStatus.CLAIMED, "claimed_at": period.starts_at, "product_id": trial.product_id,
            "transaction_id": period.transaction_id, "access_until": period.ends_at,
        }), ("status", "claimed_at", "product_id", "transaction_id", "access_until"))
        if claimed is None:
            raise ApplicationError(status=409, message=f"Deferred reward {reward.uuid} cannot be claimed")
        try:
            access_until: datetime = await self.register(period)
        except Exception as error:
            await self.settle_reward(claimed, DeferredRewardStatus.CLAIMED, reward.model_copy(update={
                "status": DeferredRewardStatus.PENDING}), ("status", "claimed_at", "product_id", "transaction_id",
                                                           "access_until"))
            self.logger.warning("referrer reward %s not registered (%s): released", reward.uuid, type(error).__name__)
            raise
        if access_until != claimed.access_until:
            claimed = await self.settle_reward(claimed, DeferredRewardStatus.CLAIMED, claimed.model_copy(update={
                "access_until": access_until}), ("access_until",)) or claimed
        self.logger.info("referrer reward %s of %s given until %s", reward.uuid, reward.referrer_id,
                         access_until.isoformat())
        return claimed

    async def store_deferred_reward(self, referrer_record: ReferralRecord, referrer_reward: PackageID) -> None:
        """Store a deferred reward for later claiming (the legacy /v1 Adapty webhook)"""
        deferred_reward = DeferredReferrerReward(
            referrer_id=referrer_record.referrer_id,
            reward_package_id=package_code(referrer_reward),
            expires_at=datetime.now(UTC) + timedelta(days=30),
            updated_at=datetime.now(UTC),
            status=DeferredRewardStatus.PENDING,
            referral_record_id=referrer_record.uuid
        )
        await get_deferred_reward_storage().create(deferred_reward)

    async def claim_single_deferred_reward(self, deferred_reward_id: UUID,
                                           referrer_id: UUID) -> DeferredReferrerReward:
        """Claim a single pending deferred reward of the referrer (``give_referrer_reward``)."""
        spec = AndQueryUnit()
        spec.add(QueryBuilder({"uuid": str(deferred_reward_id)}))
        spec.add(QueryBuilder({"referrer_id": str(referrer_id)}))
        deferred_reward = await get_deferred_reward_storage().get_single(spec=spec)

        if not deferred_reward:
            raise ApplicationError(f"Deferred reward {deferred_reward_id} not found for user {referrer_id}")

        if not deferred_reward.can_claim():
            raise ApplicationError(f"Deferred reward {deferred_reward_id} cannot be claimed")

        return await self.give_referrer_reward(deferred_reward)

    async def claim_package_reward(self, deferred_reward: DeferredReferrerReward) -> DeferredReferrerReward:
        """Apply a reward's package to the referrer and mark it claimed."""
        # Keep the reward pending: applying it would replace the user's
        # unlimited traffic with the package limit. It stays claimable
        # in case the subscription lapses before the reward expires.
        if await self.has_unlimited_traffic(deferred_reward.referrer_id):
            raise RewardUnavailableForUnlimitedTraffic()

        try:
            package_id = package_of_code(deferred_reward.reward_package_id)
        except UnknownPackageCode:
            raise ApplicationError(f"Invalid package ID: {deferred_reward.reward_package_id}")

        referrer_package: DataPackage = package_factory(package_id)
        referrer_traffic = UserTrafficInterface(user_id=deferred_reward.referrer_id)
        await referrer_traffic.add_package(referrer_package, as_new=True)

        deferred_reward.mark_claimed()

        update_spec = AndQueryUnit()
        update_spec.add(QueryBuilder({"uuid": str(deferred_reward.uuid)}))
        await get_deferred_reward_storage().update(item=deferred_reward, spec=update_spec)

        if deferred_reward.referral_record_id and deferred_reward.referred_id is None:
            # A reward of before: its entry is completed by the claim (a referral code's, by the first payment).
            referral_record = await self.find_referral_record_by_uuid(deferred_reward.referral_record_id)
            if referral_record:
                referral_code = await self.find_referral_code_by_uuid(referral_record.referral_code_id)

                if referral_code:
                    referral_code.referrer_package_id = package_id
                    await self.update_referral_code(referral_code)

                referral_record.referrer_package_id = package_id
                referral_record.mark_reward_granted()
                referral_record.mark_completed()
                await self.update_referral_record(referral_record)

        return deferred_reward

    async def get_deferred_reward(self, user_id: UUID) -> List[DeferredReferrerReward]:
        """Get all pending deferred rewards for a user"""
        spec = AndQueryUnit()
        spec.add(QueryBuilder({"referrer_id": str(user_id)}))
        spec.add(QueryBuilder({"status": DeferredRewardStatus.PENDING.value}))
        return await get_deferred_reward_storage().list(spec=spec)

    async def get_referral_record(self, referral_code_id: UUID) -> ReferralRecord:
        """Get a referral record by referral code ID"""
        spec = AndQueryUnit()
        spec.add(QueryBuilder({"referral_code_id": str(referral_code_id)}))
        from usecases.storage.shortcuts import get_referral_record_storage
        return await get_referral_record_storage().get_single(spec=spec)

    async def get_invited_users(self, referrer_id: UUID) -> List[ReferralRecord]:
        """Get all users invited by a specific referrer"""
        from usecases.storage.shortcuts import get_referral_record_storage

        storage = get_referral_record_storage()
        spec = AndQueryUnit()
        spec.add(QueryBuilder({"referrer_id": str(referrer_id)}))
        spec.add(QueryBuilder({"code_type": CodeType.USER_REFERRAL.value}))
        return await storage.list(spec=spec)
