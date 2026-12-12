import logging
from datetime import datetime, UTC
from adapters.adapty.event import AdaptyEventType
from model.account.account import ProfileTier
from model.traffic.package_code import package_code
from ..models.events import ProcessedEvent
from ..models.requests import ProcessAdaptyEventV2Request
from ..handlers.package_handler import PackageHandler
from .external_stores import (
    expires_inside_renewal_grace, held_longer_or_other_level, is_custom_store, purchased_access_level,
)
from .base_processor import BaseEventProcessor
from ...adapty_purchase import RENEWAL_GRACE


logger = logging.getLogger(__name__)


class SubscriptionEventProcessor(BaseEventProcessor):
    """Processes subscription-related events."""
    
    HANDLED_EVENTS = {
        AdaptyEventType.SUBSCRIPTION_STARTED,
        AdaptyEventType.SUBSCRIPTION_RENEWED,
        AdaptyEventType.SUBSCRIPTION_EXPIRED,
        AdaptyEventType.SUBSCRIPTION_RENEWAL_CANCELLED,
        AdaptyEventType.SUBSCRIPTION_RENEWAL_REACTIVATED
    }
    
    async def _process(self, request: ProcessAdaptyEventV2Request, user) -> ProcessedEvent:
        """Process subscription events."""
        package_handler = self._get_package_handler(request.user_id)
        
        if request.event_type == AdaptyEventType.SUBSCRIPTION_EXPIRED:
            return await self._handle_subscription_expired(request, user, package_handler)
        
        elif request.event_type in {
            AdaptyEventType.SUBSCRIPTION_STARTED,
            AdaptyEventType.SUBSCRIPTION_RENEWED
        }:
            return await self._handle_subscription_active(request, user, package_handler)
        
        elif request.event_type in {
            AdaptyEventType.SUBSCRIPTION_RENEWAL_CANCELLED,
            AdaptyEventType.SUBSCRIPTION_RENEWAL_REACTIVATED
        }:
            return await self._handle_subscription_renewal_change(request, user, package_handler)
        
        else:
            raise ValueError(f"Unhandled subscription event: {request.event_type}")
    
    async def _handle_subscription_expired(
        self,
        request: ProcessAdaptyEventV2Request,
        user,
        package_handler: PackageHandler
    ) -> ProcessedEvent:
        """Handle subscription expiration."""
        ignored = await self._foreign_tier(request, user)
        if ignored:
            return ignored
        if await expires_inside_renewal_grace(user, request):
            return await self._ignore_inside_renewal_grace(request, user)
        tier_before = user.tier.tier
        
        # Downgrade user to FREE tier
        tier_before, tier_after = await self._downgrade_user(user)
        await self._clear_custom_store_level(request, user, tier_after)
        
        # Reset to default package
        previous_limit, new_limit = await package_handler.reset_to_default()
        
        return await self._create_processed_event(
            request=request,
            action_taken=f"Subscription expired - downgraded to {tier_after.name} tier",
            tier_before=tier_before,
            tier_after=tier_after,
            package_added=None,
            package_as_new=True
        )
    
    async def _ignore_inside_renewal_grace(self, request: ProcessAdaptyEventV2Request, user) -> ProcessedEvent:
        warning = (f"{request.store} {request.event_type.value} ignored: the tier runs through its renewal grace "
                   f"until {user.tier.active_until}")
        logger.warning("%s: user_id=%s, event_id=%s", warning, request.user_id, request.event_id)
        processed_event = await self._create_processed_event(
            request=request, action_taken=warning, tier_before=user.tier.tier, tier_after=user.tier.tier
        )
        processed_event.add_warning(warning)
        return processed_event

    async def _handle_subscription_active(
        self,
        request: ProcessAdaptyEventV2Request,
        user,
        package_handler: PackageHandler
    ) -> ProcessedEvent:
        """Handle active subscription (started/renewed)."""
        tier_before = user.tier.tier
        
        # Check if subscription is expired
        expires_at = request.subscription_expires_at
        if expires_at and expires_at < datetime.now(UTC):
            ignored = await self._foreign_tier(request, user)
            if ignored:
                return ignored
            # Subscription is already expired, downgrade instead
            tier_before, tier_after = await self._downgrade_user(user)
            await self._clear_custom_store_level(request, user, tier_after)
            await package_handler.reset_to_default()
            
            return await self._create_processed_event(
                request=request,
                action_taken=f"Subscription already expired - downgraded to {tier_after.name} tier",
                tier_before=tier_before,
                tier_after=tier_after
            )
        
        access_level_id = request.access_level_id
        if is_custom_store(request.store):
            access_level_id = purchased_access_level(request)
            # A custom-store subscription (Telegram Stars, a payment method) never
            # shortens or replaces another store's plan of the account.
            if expires_at and held_longer_or_other_level(user, request, expires_at):
                warning = (f"{request.store} {request.event_type.value} ignored: the user's subscription "
                           f"({user.tier.access_level_id} until {user.tier.active_until}) runs longer or is "
                           f"another level")
                processed_event = await self._create_processed_event(
                    request=request, action_taken=warning, tier_before=tier_before, tier_after=tier_before
                )
                processed_event.add_warning(warning)
                return processed_event
            # A renewing period stays active through its grace period: the next
            # payment is registered in that window, so the tier does not lapse.
            if expires_at and request.event.event_properties.will_renew:
                expires_at = expires_at + RENEWAL_GRACE

        # Activate subscription tier
        tier_before, tier_after = await self._set_user_tier(
            user=user,
            tier=ProfileTier.SUBSCRIPTION,
            active_until=expires_at,
            access_level_id=access_level_id
        )

        # Resolve product for logging/notification metadata. Active subscription always
        # grants unlimited traffic regardless of which product/plan was purchased.
        package_id = None
        warning = None
        if request.vendor_product_id and request.store:
            try:
                product, package_id = PackageHandler.resolve_and_validate(
                    vendor_product_id=request.vendor_product_id,
                    store=request.store,
                    base_plan_id=request.base_plan_id
                )
            except Exception as e:
                warning = f"Failed to resolve product {request.vendor_product_id} from {request.store}: {str(e)}"

        # Active subscription = unlimited traffic
        await package_handler.set_unlimited()

        action_desc = f"Subscription {request.event_type.value.replace('_', ' ')} - set to {tier_after.name} tier with unlimited traffic"
        if package_id:
            action_desc += f" (product: {package_code(package_id)})"

        processed_event = await self._create_processed_event(
            request=request,
            action_taken=action_desc,
            tier_before=tier_before,
            tier_after=tier_after,
            package_added=package_id,
            package_as_new=True
        )
        if warning:
            processed_event.add_warning(warning)
        return processed_event
    
    async def _handle_subscription_renewal_change(
        self,
        request: ProcessAdaptyEventV2Request,
        user,
        package_handler: PackageHandler
    ) -> ProcessedEvent:
        """Handle subscription renewal status changes."""
        # These events don't change user tier or packages immediately
        # They just indicate future renewal behavior
        action_desc = f"Subscription renewal {request.event_type.value.replace('_', ' ')}"
        
        return await self._create_processed_event(
            request=request,
            action_taken=action_desc,
            tier_before=user.tier.tier,
            tier_after=user.tier.tier
        )