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
    get_campaign_usage_storage
)
from model.referral import ReferralCode, ReferralRecord, CampaignUsage, CodeType, ReferralCodeState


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
