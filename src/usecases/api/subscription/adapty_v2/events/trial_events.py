from datetime import datetime, UTC
from adapters.adapty.event import AdaptyEventType
from model.account.account import ProfileTier
from model.traffic.package_code import package_code
from ..models.events import ProcessedEvent
from ..models.requests import ProcessAdaptyEventV2Request
from ..handlers.package_handler import PackageHandler
from .base_processor import BaseEventProcessor


class TrialEventProcessor(BaseEventProcessor):
    """Processes trial-related events."""
    
    HANDLED_EVENTS = {
        AdaptyEventType.TRIAL_STARTED,
        AdaptyEventType.TRIAL_CONVERTED,
        AdaptyEventType.TRIAL_EXPIRED,
        AdaptyEventType.TRIAL_RENEWAL_CANCELLED,
        AdaptyEventType.TRIAL_RENEWAL_REACTIVATED
    }
    
    async def _process(self, request: ProcessAdaptyEventV2Request, user) -> ProcessedEvent:
        """Process trial events."""
        package_handler = self._get_package_handler(request.user_id)
        
        if request.event_type == AdaptyEventType.TRIAL_STARTED:
            return await self._handle_trial_started(request, user, package_handler)
        
        elif request.event_type == AdaptyEventType.TRIAL_CONVERTED:
            return await self._handle_trial_converted(request, user, package_handler)
        
        elif request.event_type == AdaptyEventType.TRIAL_EXPIRED:
            return await self._handle_trial_expired(request, user, package_handler)
        
        elif request.event_type in {
            AdaptyEventType.TRIAL_RENEWAL_CANCELLED,
            AdaptyEventType.TRIAL_RENEWAL_REACTIVATED
        }:
            return await self._handle_trial_renewal_change(request, user, package_handler)
        
        else:
            raise ValueError(f"Unhandled trial event: {request.event_type}")
    
    async def _handle_trial_started(
        self,
        request: ProcessAdaptyEventV2Request,
        user,
        package_handler: PackageHandler
    ) -> ProcessedEvent:
        """Handle trial start."""
        tier_before = user.tier.tier
        
        # Check if trial is already expired
        expires_at = request.subscription_expires_at
        if expires_at and expires_at < datetime.now(UTC):
            # Trial is already expired, downgrade instead
            tier_before, tier_after = await self._downgrade_user(user)
            await package_handler.reset_to_default()
            
            return await self._create_processed_event(
                request=request,
                action_taken=f"Trial already expired on start - downgraded to {tier_after.name} tier",
                tier_before=tier_before,
                tier_after=tier_after
            )
        
        # Activate subscription tier for trial
        tier_before, tier_after = await self._set_user_tier(
            user=user,
            tier=ProfileTier.SUBSCRIPTION,
            active_until=expires_at,
            access_level_id=request.access_level_id
        )

        # Resolve product for logging metadata. Trial = unlimited traffic.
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
                warning = f"Failed to resolve trial product {request.vendor_product_id} from {request.store}: {str(e)}"

        await package_handler.set_unlimited()

        action_desc = f"Trial started - set to {tier_after.name} tier with unlimited traffic"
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

    async def _handle_trial_converted(
        self,
        request: ProcessAdaptyEventV2Request,
        user,
        package_handler: PackageHandler
    ) -> ProcessedEvent:
        """Handle trial conversion to paid subscription."""
        tier_before = user.tier.tier

        # Check if subscription is expired
        expires_at = request.subscription_expires_at
        if expires_at and expires_at < datetime.now(UTC):
            # Subscription is already expired, downgrade instead
            tier_before, tier_after = await self._downgrade_user(user)
            await package_handler.reset_to_default()

            return await self._create_processed_event(
                request=request,
                action_taken=f"Trial converted but subscription already expired - downgraded to {tier_after.name} tier",
                tier_before=tier_before,
                tier_after=tier_after
            )

        # Continue subscription tier with new expiration
        tier_before, tier_after = await self._set_user_tier(
            user=user,
            tier=ProfileTier.SUBSCRIPTION,
            active_until=expires_at,
            access_level_id=request.access_level_id
        )

        # Resolve product for logging metadata. Paid subscription = unlimited traffic.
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
                warning = f"Failed to resolve subscription product {request.vendor_product_id} from {request.store}: {str(e)}"

        await package_handler.set_unlimited()

        action_desc = f"Trial converted to paid subscription - maintained {tier_after.name} tier with unlimited traffic"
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
    
    async def _handle_trial_expired(
        self,
        request: ProcessAdaptyEventV2Request,
        user,
        package_handler: PackageHandler
    ) -> ProcessedEvent:
        """Handle trial expiration."""
        tier_before = user.tier.tier
        
        # Downgrade user to FREE tier
        tier_before, tier_after = await self._downgrade_user(user)
        await self._clear_custom_store_level(request, user, tier_after)
        
        # Reset to default package
        await package_handler.reset_to_default()
        
        return await self._create_processed_event(
            request=request,
            action_taken=f"Trial expired - downgraded to {tier_after.name} tier",
            tier_before=tier_before,
            tier_after=tier_after
        )
    
    async def _handle_trial_renewal_change(
        self,
        request: ProcessAdaptyEventV2Request,
        user,
        package_handler: PackageHandler
    ) -> ProcessedEvent:
        """Handle trial renewal status changes."""
        # These events don't change user tier or packages immediately
        # They just indicate future renewal behavior
        action_desc = f"Trial renewal {request.event_type.value.replace('_', ' ')}"
        
        return await self._create_processed_event(
            request=request,
            action_taken=action_desc,
            tier_before=user.tier.tier,
            tier_after=user.tier.tier
        )