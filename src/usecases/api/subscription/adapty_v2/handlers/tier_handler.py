import logging
from datetime import datetime
from typing import Optional
from model.account import UserAccount
from model.account.account import ProfileTier
from sdk.usecase.use_case import ApplicationError
from ...lifetime_policy import lifetime_blocks_tier_change
from .user_handler import UserHandler

logger = logging.getLogger(__name__)


class InvalidTierTransitionError(ApplicationError):
    """Error for invalid tier transitions."""
    pass


class TierHandler:
    """Handles user tier operations for Adapty processing."""
    
    @classmethod
    async def set_user_tier(
        cls,
        user: UserAccount,
        tier: ProfileTier,
        active_until: Optional[datetime] = None,
        access_level_id: Optional[str] = None
    ) -> tuple[ProfileTier, ProfileTier]:
        """
        Set user tier with proper validation and lifetime protection.

        A LIFETIME user stays LIFETIME: a write to any other tier is refused (nothing
        is stored, the current tier is returned). Only ``downgrade_user`` can end
        LIFETIME, on the manual revoke path; see ``lifetime_policy``.

        Args:
            user: The user account
            tier: The new tier to set
            active_until: When the tier expires (for subscriptions)
            access_level_id: The access level ID from Adapty

        Returns:
            Tuple of (previous_tier, new_tier)

        Raises:
            InvalidTierTransitionError: If tier transition is invalid
        """
        previous_tier = user.tier.tier

        if lifetime_blocks_tier_change(user, tier):
            logger.warning(f"Tier change to {tier.name} refused, user has LIFETIME: user_id={user.uuid}")
            return previous_tier, previous_tier

        # Validate tier transition logic
        cls._validate_tier_transition(previous_tier, tier, active_until)

        # Update user tier
        user.tier.tier = tier
        user.tier.active_until = active_until
        changed_fields = ["tier", "active_until"]
        if access_level_id is not None:
            user.tier.access_level_id = access_level_id
            changed_fields.append("access_level_id")

        # Persist only the fields we changed to avoid clobbering concurrent writers.
        await UserHandler.persist_tier_fields(user, *changed_fields)

        return previous_tier, tier

    @classmethod
    async def downgrade_user(
        cls,
        user: UserAccount,
        tier: ProfileTier = ProfileTier.FREE,
        revoke_lifetime: bool = False
    ) -> tuple[ProfileTier, ProfileTier]:
        """
        Downgrade user to specified tier (default FREE).

        A LIFETIME user is not downgraded (nothing is stored, the current tier is
        returned) unless ``revoke_lifetime`` is passed by the manual revoke path.

        Args:
            user: The user account
            tier: The tier to downgrade to
            revoke_lifetime: Explicit manual revoke of a LIFETIME tier

        Returns:
            Tuple of (previous_tier, new_tier)
        """
        previous_tier = user.tier.tier

        # Only downgrade if not already at target tier
        if user.tier.tier == tier:
            return previous_tier, tier

        if lifetime_blocks_tier_change(user, tier, revoke_lifetime):
            logger.warning(f"Downgrade to {tier.name} refused, user has LIFETIME: user_id={user.uuid}")
            return previous_tier, previous_tier

        # Update user tier
        user.tier.tier = tier
        user.tier.active_until = None

        # Persist only the fields we changed to avoid clobbering concurrent writers.
        await UserHandler.persist_tier_fields(user, "tier", "active_until")

        return previous_tier, tier

    @classmethod
    def should_update_tier(
        cls, 
        user: UserAccount, 
        new_tier: ProfileTier, 
        active_until: Optional[datetime]
    ) -> bool:
        """
        Check if tier should be updated.
        
        Args:
            user: The user account
            new_tier: The proposed new tier
            active_until: The proposed expiration
            
        Returns:
            True if tier should be updated
        """
        if new_tier != user.tier.tier:
            return True
        
        if active_until != user.tier.active_until:
            return True
        
        return False
    
    @classmethod
    def _validate_tier_transition(
        cls,
        from_tier: ProfileTier,
        to_tier: ProfileTier,
        active_until: Optional[datetime]
    ) -> None:
        """
        Validate tier transition rules.
        
        Args:
            from_tier: Current tier
            to_tier: Target tier
            active_until: Expiration date
            
        Raises:
            InvalidTierTransitionError: If transition is invalid
        """
        # Subscription tiers must have expiration
        if to_tier == ProfileTier.SUBSCRIPTION and active_until is None:
            raise InvalidTierTransitionError(
                status=400,
                message="SUBSCRIPTION tier requires active_until date"
            )
        
        # Lifetime tiers should not have expiration
        if to_tier == ProfileTier.LIFETIME and active_until is not None:
            raise InvalidTierTransitionError(
                status=400,
                message="LIFETIME tier should not have active_until date"
            )
        
        # Check if expiration is in the future for subscription tiers
        if (to_tier == ProfileTier.SUBSCRIPTION and 
            active_until and
            active_until < datetime.now(datetime.now().astimezone().tzinfo)):
            raise InvalidTierTransitionError(
                status=400,
                message="Subscription expiration date must be in the future"
            )
    
    @classmethod
    def is_tier_expired(cls, user: UserAccount) -> bool:
        """
        Check if user's current tier is expired.
        
        Args:
            user: The user account
            
        Returns:
            True if tier is expired
        """
        if not user.tier.active_until:
            return False
        
        return user.tier.active_until < datetime.now(datetime.now().astimezone().tzinfo)
    
    @classmethod
    def get_tier_description(cls, tier: ProfileTier) -> str:
        """
        Get human-readable description of tier.
        
        Args:
            tier: The profile tier
            
        Returns:
            Description string
        """
        descriptions = {
            ProfileTier.FREE: "Free",
            ProfileTier.SUBSCRIPTION: "Subscription", 
            ProfileTier.CONSUMABLE_ACTIVE: "Consumable Active",
            ProfileTier.THIRD: "Third",
            ProfileTier.LIFETIME: "Lifetime"
        }
        
        return descriptions.get(tier, f"Unknown ({tier.value})")
