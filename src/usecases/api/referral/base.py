"""Base use case for referral operations with database queries."""

import re
from uuid import UUID
from typing import List, Optional
from datetime import datetime, UTC
from sdk.usecase.use_case import BaseUseCase
from sdk.repository.mongo.query_builder import AndQueryUnit, QueryBuilder, QueryUnit
from usecases.storage.shortcuts import (
    get_referral_code_storage,
    get_referral_record_storage,
    get_campaign_usage_storage,
    get_deferred_reward_storage,
)
from model.referral import ReferralCode, ReferralRecord, CampaignUsage, CodeType, ReferralCodeState, ReferralStatus
from model.referral.deferred_reward import (DeferredReferrerReward, DeferredRewardStatus,
                                            is_referrer_reward_transaction)


class BaseReferralUseCase(BaseUseCase):
    """Base class for referral operations providing common database queries."""

    # ==================== ReferralCode Queries ====================

    @classmethod
    async def find_referral_code_by_code(cls, code: str) -> Optional[ReferralCode]:
        """Find referral code by code string (case insensitive, literal match)."""
        storage = get_referral_code_storage()
        spec = QueryBuilder({"code": {"$regex": f"^{re.escape(code)}$", "$options": "i"}})
        return await storage.get_single(spec=spec)

    @classmethod
    async def find_referral_code_by_uuid(cls, code_uuid: UUID) -> Optional[ReferralCode]:
        """Find referral code by UUID."""
        storage = get_referral_code_storage()
        spec = QueryBuilder({"uuid": str(code_uuid)})
        return await storage.get_single(spec=spec)

    @classmethod
    async def get_user_active_codes(cls, user_id: UUID) -> List[ReferralCode]:
        """Get all active referral codes for a user."""
        storage = get_referral_code_storage()
        spec = AndQueryUnit()
        spec.add(QueryBuilder({"referrer_id": str(user_id)}))
        spec.add(QueryBuilder({"is_active": True}))
        spec.add(QueryBuilder({"state": ReferralCodeState.ACTIVE.value}))
        return await storage.list(spec=spec)

    @classmethod
    async def get_user_all_codes(cls, user_id: UUID) -> List[ReferralCode]:
        """Get all referral codes (active and historical) for a user."""
        storage = get_referral_code_storage()
        spec = QueryBuilder({"referrer_id": str(user_id)})
        return await storage.list(spec=spec)

    @classmethod
    async def get_user_referral_code(cls, user_id: UUID) -> Optional[ReferralCode]:
        """Get user's first active USER_REFERRAL type code."""
        storage = get_referral_code_storage()
        spec = AndQueryUnit()
        spec.add(QueryBuilder({"referrer_id": str(user_id)}))
        spec.add(QueryBuilder({"code_type": CodeType.USER_REFERRAL.value}))
        spec.add(QueryBuilder({"is_active": True}))
        spec.add(QueryBuilder({"state": ReferralCodeState.ACTIVE.value}))

        codes = await storage.list(spec=spec)
        return codes[0] if codes else None

    @classmethod
    async def get_active_codes_count(cls, user_id: UUID) -> int:
        """Get count of user's active referral codes."""
        codes = await cls.get_user_active_codes(user_id)
        return len(codes)

    @classmethod
    async def get_expired_codes(cls, user_id: Optional[UUID] = None) -> List[ReferralCode]:
        """Get expired but still marked as active codes."""
        storage = get_referral_code_storage()
        spec = AndQueryUnit()

        if user_id:
            spec.add(QueryBuilder({"referrer_id": str(user_id)}))

        spec.add(QueryBuilder({"is_active": True}))
        spec.add(QueryBuilder({"state": ReferralCodeState.ACTIVE.value}))
        spec.add(QueryBuilder({"expires_at": {"$lt": datetime.now(UTC)}}))

        return await storage.list(spec=spec)

    @classmethod
    async def create_referral_code(cls, code: ReferralCode) -> ReferralCode:
        """Create a new referral code."""
        storage = get_referral_code_storage()
        await storage.create(item=code)
        return code

    @classmethod
    async def update_referral_code(cls, code: ReferralCode) -> None:
        """Update an existing referral code."""
        storage = get_referral_code_storage()
        spec = QueryUnit()
        spec.add(QueryBuilder({"uuid": str(code.uuid)}))
        await storage.update(item=code, spec=spec)

    @classmethod
    async def take_referral_code_use(cls, code_uuid: UUID) -> Optional[ReferralCode]:
        """Take one use of the code, in one atomic step, while it has a use left.

        Concurrent applications of the same code cannot together exceed its max_uses: the
        count is incremented only while it is below the limit and the code is active. The
        code that reaches its limit is marked completed.

        Returns:
            The code with the use counted, None when it had no use left (nothing was written).
        """
        storage = get_referral_code_storage()
        spec = AndQueryUnit()
        spec.add(QueryBuilder({"uuid": str(code_uuid)}))
        spec.add(QueryBuilder({"is_active": True}))
        spec.add(QueryBuilder({"state": ReferralCodeState.ACTIVE.value}))
        spec.add(QueryBuilder({"$expr": {"$lt": ["$current_uses", "$max_uses"]}}))
        code = await storage.update_matching(spec=spec, custom_update_set={"$inc": {"current_uses": 1}})
        if code is None or code.current_uses < code.max_uses:
            return code

        code.mark_as_completed()
        completed_spec = AndQueryUnit()
        completed_spec.add(QueryBuilder({"uuid": str(code_uuid)}))
        completed_spec.add(QueryBuilder({"$expr": {"$gte": ["$current_uses", "$max_uses"]}}))
        await storage.update_custom(
            spec=completed_spec,
            custom_update_set={"$set": {"state": code.state.value, "is_active": code.is_active}},
        )
        return code

    # ==================== ReferralRecord Queries ====================

    @classmethod
    async def find_referral_record_by_referred_user(
        cls,
        referred_user_id: UUID,
        code_type: Optional[CodeType] = None
    ) -> Optional[ReferralRecord]:
        """Find referral record by referred user ID."""
        storage = get_referral_record_storage()
        spec = AndQueryUnit()
        spec.add(QueryBuilder({"referred_id": str(referred_user_id)}))

        if code_type:
            spec.add(QueryBuilder({"code_type": code_type.value}))

        return await storage.get_single(spec=spec)

    @classmethod
    async def find_referral_record_by_uuid(cls, record_uuid: UUID) -> Optional[ReferralRecord]:
        """Find referral record by UUID."""
        storage = get_referral_record_storage()
        spec = QueryBuilder({"uuid": str(record_uuid)})
        return await storage.get_single(spec=spec)

    @classmethod
    async def create_referral_record(cls, record: ReferralRecord) -> ReferralRecord:
        """Create a new referral record."""
        storage = get_referral_record_storage()
        await storage.create(item=record)
        return record

    @classmethod
    async def update_referral_record(cls, record: ReferralRecord) -> None:
        """Update an existing referral record."""
        storage = get_referral_record_storage()
        spec = QueryUnit()
        spec.add(QueryBuilder({"uuid": str(record.uuid)}))
        await storage.update(item=record, spec=spec)

    @classmethod
    def connection_reward_spec(cls, user_id: UUID) -> AndQueryUnit:
        """
        The account's entry of a person's referral code whose reward waits for its first VPN connection; an invalid
        entry (the referrer's own account entered the code) waits for nothing.
        """
        spec = AndQueryUnit()
        spec.add(QueryBuilder({"referred_id": str(user_id)}))
        spec.add(QueryBuilder({"code_type": CodeType.USER_REFERRAL.value}))
        spec.add(QueryBuilder({"reward_granted_at": None}))
        spec.add(QueryBuilder({"status": {"$ne": ReferralStatus.INVALID.value}}))
        return spec

    @classmethod
    async def take_connection_reward(cls, user_id: UUID) -> Optional[ReferralRecord]:
        """
        Mark the reward of the account's referral code entry given, in one step, while it waits: of two connections
        at once one takes it. None when no reward waits (nothing was written).
        """
        return await get_referral_record_storage().update_matching(
            spec=cls.connection_reward_spec(user_id),
            custom_update_set={"$set": {"reward_granted_at": datetime.now(UTC).isoformat()}})

    @classmethod
    async def release_connection_reward(cls, record: ReferralRecord) -> None:
        """Let the reward of ``record`` wait for the next connection again (it was not given)."""
        await get_referral_record_storage().update_custom(
            spec=QueryBuilder({"uuid": str(record.uuid)}), custom_update_set={"$set": {"reward_granted_at": None}})

    @classmethod
    async def invalidate_referral_record(cls, record_id: UUID) -> None:
        """Mark the entry invalid: it gives nobody anything (the referrer's own account entered the code)."""
        await get_referral_record_storage().update_custom(
            spec=QueryBuilder({"uuid": str(record_id)}),
            custom_update_set={"$set": {"status": ReferralStatus.INVALID.value}})

    # ==================== DeferredReferrerReward Queries ====================

    @classmethod
    async def find_awaiting_reward(cls, referred_id: UUID) -> Optional[DeferredReferrerReward]:
        """The referrer's reward that waits for the first paid purchase of ``referred_id``; None for none."""
        spec = AndQueryUnit()
        spec.add(QueryBuilder({"referred_id": str(referred_id)}))
        spec.add(QueryBuilder({"status": DeferredRewardStatus.AWAITING_PAYMENT.value}))
        return await get_deferred_reward_storage().get_single(spec=spec)

    @classmethod
    async def find_given_reward(cls, transaction_id: str) -> Optional[DeferredReferrerReward]:
        """The referrer's reward whose premium Adapty knows under ``transaction_id``; None when it is none's."""
        if not is_referrer_reward_transaction(transaction_id):
            return None
        return await get_deferred_reward_storage().get_single(spec=QueryBuilder({"transaction_id": transaction_id}))

    @classmethod
    async def count_earned_rewards(cls, referrer_id: UUID, year: int) -> int:
        """The rewards the referrer earned in ``year`` (pending or claimed): what the yearly cap counts."""
        spec = AndQueryUnit()
        spec.add(QueryBuilder({"referrer_id": str(referrer_id)}))
        spec.add(QueryBuilder({"earned_year": year}))
        spec.add(QueryBuilder({"status": {"$in": [DeferredRewardStatus.PENDING.value,
                                                   DeferredRewardStatus.CLAIMED.value]}}))
        return await get_deferred_reward_storage().count(spec=spec)

    @classmethod
    async def settle_reward(cls, reward: DeferredReferrerReward, status: DeferredRewardStatus,
                            settled: DeferredReferrerReward,
                            fields: tuple[str, ...]) -> Optional[DeferredReferrerReward]:
        """
        Write ``fields`` of ``settled`` to the reward, in one step, while it is still of ``status``: of two
        settlements at once one writes. The reward as written; None when it was no longer of ``status``.
        """
        spec = AndQueryUnit()
        spec.add(QueryBuilder({"uuid": str(reward.uuid)}))
        spec.add(QueryBuilder({"status": status.value}))
        values = settled.model_copy(update={"updated_at": datetime.now(UTC)}).serialize()
        return await get_deferred_reward_storage().update_matching(
            spec=spec, custom_update_set={"$set": {field: values[field] for field in (*fields, "updated_at")}})

    # ==================== CampaignUsage Queries ====================

    @classmethod
    async def find_campaign_usage(
        cls,
        user_id: UUID,
        campaign_id: str
    ) -> Optional[CampaignUsage]:
        """Check if user has already used a campaign."""
        storage = get_campaign_usage_storage()
        spec = AndQueryUnit()
        spec.add(QueryBuilder({"user_id": str(user_id)}))
        spec.add(QueryBuilder({"campaign_id": campaign_id}))
        return await storage.get_single(spec=spec)

    @classmethod
    async def create_campaign_usage(cls, usage: CampaignUsage) -> CampaignUsage:
        """Record campaign usage."""
        storage = get_campaign_usage_storage()
        await storage.create(item=usage)
        return usage
