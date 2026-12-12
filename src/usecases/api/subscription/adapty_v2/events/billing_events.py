from adapters.adapty.event import AdaptyEventType
from model.account.account import ProfileTier
from ..models.events import ProcessedEvent
from ..models.requests import ProcessAdaptyEventV2Request
from ..handlers.package_handler import PackageHandler
from .base_processor import BaseEventProcessor


class BillingEventProcessor(BaseEventProcessor):
    """Processes billing and payment-related events."""
    
    HANDLED_EVENTS = {
        AdaptyEventType.BILLING_ISSUE_DETECTED,
        AdaptyEventType.ENTERED_GRACE_PERIOD,
        AdaptyEventType.SUBSCRIPTION_REFUNDED,
        AdaptyEventType.SUBSCRIPTION_PAUSED
    }
    
    async def _process(self, request: ProcessAdaptyEventV2Request, user) -> ProcessedEvent:
        """Process billing events."""
        package_handler = self._get_package_handler(request.user_id)
        
        if request.event_type == AdaptyEventType.BILLING_ISSUE_DETECTED:
            return await self._handle_billing_issue(request, user, package_handler)
        
        elif request.event_type == AdaptyEventType.ENTERED_GRACE_PERIOD:
            return await self._handle_grace_period(request, user, package_handler)
        
        elif request.event_type == AdaptyEventType.SUBSCRIPTION_REFUNDED:
            return await self._handle_subscription_refund(request, user, package_handler)
        
        elif request.event_type == AdaptyEventType.SUBSCRIPTION_PAUSED:
            return await self._handle_subscription_pause(request, user, package_handler)
        
        else:
            raise ValueError(f"Unhandled billing event: {request.event_type}")
    
    async def _handle_billing_issue(
        self,
        request: ProcessAdaptyEventV2Request,
        user,
        package_handler: PackageHandler
    ) -> ProcessedEvent:
        """Handle billing issue detection."""
        # Billing issues are typically warnings - don't immediately downgrade
        # User might still have active subscription until it expires
        
        action_desc = "Billing issue detected - user notified, monitoring subscription status"
        
        processed_event = await self._create_processed_event(
            request=request,
            action_taken=action_desc,
            tier_before=user.tier.tier,
            tier_after=user.tier.tier
        )
        
        processed_event.add_warning("Billing issue detected - subscription may be at risk")
        return processed_event
    
    async def _handle_grace_period(
        self,
        request: ProcessAdaptyEventV2Request,
        user,
        package_handler: PackageHandler
    ) -> ProcessedEvent:
        """Handle entering grace period."""
        # During grace period, user retains access but is at risk
        # Don't downgrade immediately, but add warning
        
        action_desc = "Entered grace period - subscription access maintained temporarily"
        
        processed_event = await self._create_processed_event(
            request=request,
            action_taken=action_desc,
            tier_before=user.tier.tier,
            tier_after=user.tier.tier
        )
        
        processed_event.add_warning("User in grace period - subscription access may end soon")
        return processed_event
    
    async def _handle_subscription_refund(
        self,
        request: ProcessAdaptyEventV2Request,
        user,
        package_handler: PackageHandler
    ) -> ProcessedEvent:
        """Handle subscription refund."""
        ignored = await self._foreign_tier(request, user)
        if ignored:
            return ignored
        tier_before = user.tier.tier
        
        # Refund typically means immediate downgrade
        tier_before, tier_after = await self._downgrade_user(user)
        await self._clear_custom_store_level(request, user, tier_after)
        
        # Reset to default package
        await package_handler.reset_to_default()
        
        refund_desc = f"Subscription refunded - downgraded to {tier_after.name} tier"
        if request.vendor_product_id:
            refund_desc += f" (product: {request.vendor_product_id})"
        
        return await self._create_processed_event(
            request=request,
            action_taken=refund_desc,
            tier_before=tier_before,
            tier_after=tier_after
        )
    
    async def _handle_subscription_pause(
        self,
        request: ProcessAdaptyEventV2Request,
        user,
        package_handler: PackageHandler
    ) -> ProcessedEvent:
        """Handle subscription pause (Android only)."""
        # Paused subscriptions typically maintain current state
        # but might need special handling depending on business logic
        
        action_desc = "Subscription paused - maintaining current access level"
        
        processed_event = await self._create_processed_event(
            request=request,
            action_taken=action_desc,
            tier_before=user.tier.tier,
            tier_after=user.tier.tier
        )
        
        processed_event.add_warning("Subscription is paused - monitoring for status changes")
        return processed_event