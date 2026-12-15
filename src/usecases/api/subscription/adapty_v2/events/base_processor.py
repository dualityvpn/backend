import logging
from abc import ABC, abstractmethod
from datetime import datetime
from typing import Optional
from uuid import UUID
from model.account import UserAccount
from model.account.account import ProfileTier
from model.traffic.package import PackageID
from ..models.events import ProcessedEvent
from ..models.requests import ProcessAdaptyEventV2Request
from ..handlers.user_handler import UserHandler
from ..handlers.package_handler import PackageHandler
from ..handlers.tier_handler import TierHandler
from .external_stores import is_custom_store, tier_is_this_purchase
from ...lifetime_policy import LIFETIME_IGNORED, lifetime_blocks_event

logger = logging.getLogger(__name__)


class BaseEventProcessor(ABC):
    """Base class for all event processors."""
    
    def __init__(self):
        self.user_handler = UserHandler()
        self.tier_handler = TierHandler()
    
    HANDLED_EVENTS: set = set()

    async def process(self, request: ProcessAdaptyEventV2Request) -> ProcessedEvent:
        """
        Process the event and return result.

        Every event passes the LIFETIME rule here before a processor sees it: for a
        LIFETIME user anything but a manual grant/revoke is acknowledged unchanged.

        Args:
            request: The event processing request

        Returns:
            Processed event result
        """
        if request.event_type not in self.HANDLED_EVENTS:
            raise ValueError(f"Event type {request.event_type} not handled by {type(self).__name__}")

        user = await self._get_user(request.user_id)
        if lifetime_blocks_event(user, request.event):
            return await self._ignore_for_lifetime(request, user)
        return await self._process(request, user)

    async def _foreign_tier(self, request: ProcessAdaptyEventV2Request, user: UserAccount) -> ProcessedEvent | None:
        """A custom-store event that would end a tier this purchase did not write: acknowledged, nothing changed."""
        if not is_custom_store(request.store):
            return None
        if await tier_is_this_purchase(user, request):
            return None
        warning = f"{request.store} {request.event_type.value} ignored: {self._why_not_this_purchase(user)}"
        logger.warning("%s: user_id=%s, event_id=%s", warning, request.user_id, request.event_id)
        processed_event = await self._create_processed_event(
            request=request, action_taken=warning, tier_before=user.tier.tier, tier_after=user.tier.tier
        )
        processed_event.add_warning(warning)
        return processed_event

    @staticmethod
    def _why_not_this_purchase(user: UserAccount) -> str:
        if user.tier.tier != ProfileTier.SUBSCRIPTION:
            # Its other event (access level or subscription) already ended it.
            return f"the tier has already ended ({user.tier.tier.name})"
        return "the user's tier is not this purchase's"

    async def _clear_custom_store_level(
        self, request: ProcessAdaptyEventV2Request, user: UserAccount, tier_after: ProfileTier
    ) -> None:
        """
        Clear the access level when a custom-store event (Telegram Stars, a
        voucher, a payment method) has ended the tier. Its inactive access level event, which clears
        it for the other stores, is skipped once the tier is FREE.
        """
        if not is_custom_store(request.store):
            return
        if tier_after != ProfileTier.FREE:
            return
        user.tier.access_level_id = None
        await self.user_handler.persist_tier_fields(user, "access_level_id")

    @abstractmethod
    async def _process(self, request: ProcessAdaptyEventV2Request, user: UserAccount) -> ProcessedEvent:
        """Process an event that the LIFETIME rule let through."""
        pass

    async def _ignore_for_lifetime(
        self,
        request: ProcessAdaptyEventV2Request,
        user: UserAccount
    ) -> ProcessedEvent:
        """Acknowledge an event without changing a LIFETIME user."""
        logger.warning(f"{LIFETIME_IGNORED}: user_id={request.user_id}, event_id={request.event_id}")
        processed_event = await self._create_processed_event(
            request=request,
            action_taken=f"{LIFETIME_IGNORED} - {request.event_type.value} not applied",
            tier_before=user.tier.tier,
            tier_after=user.tier.tier
        )
        processed_event.add_warning(LIFETIME_IGNORED)
        return processed_event

    async def _create_processed_event(
        self,
        request: ProcessAdaptyEventV2Request,
        action_taken: str,
        tier_before: Optional[ProfileTier] = None,
        tier_after: Optional[ProfileTier] = None,
        package_added: Optional[PackageID] = None,
        package_as_new: Optional[bool] = None
    ) -> ProcessedEvent:
        """
        Create a ProcessedEvent instance.
        
        Args:
            request: The original request
            action_taken: Description of action taken
            tier_before: Tier before processing
            tier_after: Tier after processing
            package_added: Package that was added
            package_as_new: Whether package was added as new
            
        Returns:
            ProcessedEvent instance
        """
        return ProcessedEvent(
            event_id=request.event_id,
            event_type=request.event_type,
            user_id=request.user_id,
            vendor_product_id=request.vendor_product_id,
            subscription_expires_at=request.subscription_expires_at,
            is_lifetime=request.is_lifetime,
            access_level_id=request.access_level_id,
            action_taken=action_taken,
            tier_before=tier_before,
            tier_after=tier_after,
            package_added=package_added,
            package_as_new=package_as_new
        )
    
    async def _get_user(self, user_id: UUID) -> UserAccount:
        """Get user by ID."""
        return await self.user_handler.get_user(user_id)
    
    def _get_package_handler(self, user_id: UUID) -> PackageHandler:
        """Get package handler for user."""
        return PackageHandler(user_id)
    
    async def _set_user_tier(
        self,
        user: UserAccount,
        tier: ProfileTier,
        active_until: Optional[datetime] = None,
        access_level_id: Optional[str] = None
    ) -> tuple[ProfileTier, ProfileTier]:
        """Set user tier."""
        return await self.tier_handler.set_user_tier(user, tier, active_until, access_level_id)
    
    async def _activate_subscription(
        self,
        user: UserAccount,
        package_handler: PackageHandler,
        active_until: Optional[datetime],
        access_level_id: Optional[str],
    ) -> tuple[ProfileTier, ProfileTier]:
        """Put the user on the SUBSCRIPTION tier until ``active_until``: an active subscription has unlimited traffic."""
        tiers = await self._set_user_tier(
            user=user,
            tier=ProfileTier.SUBSCRIPTION,
            active_until=active_until,
            access_level_id=access_level_id
        )
        await package_handler.set_unlimited()
        return tiers

    async def _downgrade_user(
        self,
        user: UserAccount,
        tier: ProfileTier = ProfileTier.FREE,
        revoke_lifetime: bool = False
    ) -> tuple[ProfileTier, ProfileTier]:
        """Downgrade user. ``revoke_lifetime`` is for the manual revoke path only."""
        return await self.tier_handler.downgrade_user(user, tier, revoke_lifetime=revoke_lifetime)
