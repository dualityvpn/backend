import logging

from adapters.adapty.event import AdaptyEventType
from model.account.account import ProfileTier
from model.traffic.package import PackageID
from model.traffic.package_code import package_code
from ..models.events import ProcessedEvent
from ..models.requests import ProcessAdaptyEventV2Request
from ..handlers.package_handler import PackageHandler
from .external_stores import is_custom_store
from .base_processor import BaseEventProcessor


logger = logging.getLogger(__name__)


class PurchaseEventProcessor(BaseEventProcessor):
    """Processes one-time purchase events."""
    
    HANDLED_EVENTS = {
        AdaptyEventType.NON_SUBSCRIPTION_PURCHASE,
        AdaptyEventType.NON_SUBSCRIPTION_PURCHASE_REFUNDED
    }
    
    async def _process(self, request: ProcessAdaptyEventV2Request, user) -> ProcessedEvent:
        """Process purchase events."""
        package_handler = self._get_package_handler(request.user_id)
        
        if request.event_type == AdaptyEventType.NON_SUBSCRIPTION_PURCHASE:
            return await self._handle_purchase(request, user, package_handler)
        
        elif request.event_type == AdaptyEventType.NON_SUBSCRIPTION_PURCHASE_REFUNDED:
            return await self._handle_purchase_refund(request, user, package_handler)
        
        else:
            raise ValueError(f"Unhandled purchase event: {request.event_type}")
    
    async def _handle_purchase(
        self,
        request: ProcessAdaptyEventV2Request,
        user,
        package_handler: PackageHandler
    ) -> ProcessedEvent:
        """Handle one-time purchase."""
        tier_before = user.tier.tier
        
        # Handle lifetime purchases
        if request.is_lifetime:
            tier_before, tier_after = await self._set_user_tier(
                user=user,
                tier=ProfileTier.LIFETIME,
                access_level_id=request.access_level_id
            )
            
            # Set unlimited traffic for lifetime
            await package_handler.set_unlimited()
            
            return await self._create_processed_event(
                request=request,
                action_taken=f"Lifetime purchase - upgraded to {tier_after.name} tier with unlimited traffic",
                tier_before=tier_before,
                tier_after=tier_after
            )
        
        # Handle data package purchases
        if not request.vendor_product_id:
            # No product ID specified, can't process
            processed_event = await self._create_processed_event(
                request=request,
                action_taken="Purchase event received but no product ID specified",
                tier_before=tier_before,
                tier_after=tier_before
            )
            processed_event.add_warning("No vendor_product_id in purchase event")
            return processed_event
        
        # Validate store is present
        if not request.store:
            processed_event = await self._create_processed_event(
                request=request,
                action_taken="Purchase event received but no store specified",
                tier_before=tier_before,
                tier_after=tier_before
            )
            processed_event.add_warning("No store in purchase event")
            return processed_event

        # Resolve and validate product
        try:
            product, package_id = PackageHandler.resolve_and_validate(
                vendor_product_id=request.vendor_product_id,
                store=request.store,
                base_plan_id=request.base_plan_id
            )
        except Exception as e:
            processed_event = await self._create_processed_event(
                request=request,
                action_taken=f"Purchase failed - invalid/unknown product: {request.vendor_product_id} from {request.store}",
                tier_before=tier_before,
                tier_after=tier_before
            )
            processed_event.add_error(str(e))
            return processed_event

        # A subscription product of a custom store: its access level event gives the subscription, not a package.
        if is_custom_store(request.store) and product.period_months:
            return await self._create_processed_event(
                request=request,
                action_taken=f"{request.store} subscription purchase - applied by its access level event",
                tier_before=tier_before,
                tier_after=tier_before
            )

        # Determine if package should be added as new or extended
        current_package = await package_handler.current_package()
        can_extend = current_package.id in {PackageID.SMALL, PackageID.MEDIUM, PackageID.DEFAULT}
        as_new = not can_extend

        # Add the package (including manual grants)
        try:
            previous_limit, new_limit = await package_handler.add_package(
                package_id=package_id,
                as_new=as_new
            )
        except Exception as e:
            processed_event = await self._create_processed_event(
                request=request,
                action_taken=f"Package purchase failed for {package_code(package_id)}",
                tier_before=tier_before,
                tier_after=tier_before
            )
            processed_event.add_error(f"Failed to add package: {str(e)}")
            return processed_event
        
        # Set user to consumable active tier
        tier_before, tier_after = await self._set_user_tier(
            user=user,
            tier=ProfileTier.CONSUMABLE_ACTIVE,
            access_level_id=request.access_level_id
        )
        
        action_desc = f"Data package purchased - {package_code(package_id)} {'added as new' if as_new else 'extended'}"
        action_desc += f", upgraded to {tier_after.name} tier"
        
        return await self._create_processed_event(
            request=request,
            action_taken=action_desc,
            tier_before=tier_before,
            tier_after=tier_after,
            package_added=package_id,
            package_as_new=as_new
        )
    
    async def _handle_purchase_refund(
        self,
        request: ProcessAdaptyEventV2Request,
        user,
        package_handler: PackageHandler
    ) -> ProcessedEvent:
        """Handle purchase refund."""
        tier_before = user.tier.tier

        # A custom-store purchase ends the tier only while the tier is still its own;
        # its inactive access level event carries the expiry this is checked against.
        ignored = await self._foreign_tier(request, user)
        if ignored:
            return ignored
        
        # For refunds, typically downgrade user to FREE tier
        # This is a conservative approach - in production you might want more nuanced logic
        tier_before, tier_after = await self._downgrade_user(user)
        await self._clear_custom_store_level(request, user, tier_after)
        
        # Reset to default package
        await package_handler.reset_to_default()
        
        refund_desc = "Purchase refunded"
        if request.vendor_product_id:
            refund_desc += f" for {request.vendor_product_id}"
        refund_desc += f" - downgraded to {tier_after.name} tier"
        
        return await self._create_processed_event(
            request=request,
            action_taken=refund_desc,
            tier_before=tier_before,
            tier_after=tier_after
        )