import logging
import asyncio
import time
from typing import Self
from uuid import UUID
from adapters.adapty.event import AdaptyEventType
from adapters.telegram import get_herald
from adapters.telegram.alert import alert
from sdk.usecase.use_case import BaseUseCase, BaseUseCaseResponse, ApplicationError
from model.partner import is_premium_trial_transaction
from model.traffic.package import PackageID
from model.traffic.package_code import package_code
from usecases.api.referral.service import ReferralService
from usecases.api.partner.record_sale import RecordPartnerSaleUseCase
from model.referral import ReferralRecord
from .models.requests import ProcessAdaptyEventV2Request
from .models.responses import ProcessAdaptyEventV2Response
from .models.events import ProcessedEvent
from .validators.event_validator import EventValidator, ValidationError
from .validators.deduplication import DeduplicationService, DeduplicationError
from .events.subscription_events import SubscriptionEventProcessor
from .events.trial_events import TrialEventProcessor
from .events.purchase_events import PurchaseEventProcessor
from .events.billing_events import BillingEventProcessor
from .events.access_events import AccessEventProcessor
from .handlers.user_handler import UserNotFoundError
from .partner_sale import partner_sale_request

logger = logging.getLogger(__name__)


class ProcessAdaptyEventV2UseCase(BaseUseCase):
    """
    Enhanced Adapty event processor v2 with improved architecture.
    
    Features:
    - Event validation and deduplication
    - Modular event processors
    - Comprehensive logging and error handling
    - Enhanced notifications
    - Better separation of concerns
    """
    
    def __init__(self):
        super().__init__()
        self.deduplication_service = DeduplicationService()
        self.event_processors = {
            # Subscription events
            AdaptyEventType.SUBSCRIPTION_STARTED: SubscriptionEventProcessor(),
            AdaptyEventType.SUBSCRIPTION_RENEWED: SubscriptionEventProcessor(),
            AdaptyEventType.SUBSCRIPTION_EXPIRED: SubscriptionEventProcessor(),
            AdaptyEventType.SUBSCRIPTION_RENEWAL_CANCELLED: SubscriptionEventProcessor(),
            AdaptyEventType.SUBSCRIPTION_RENEWAL_REACTIVATED: SubscriptionEventProcessor(),
            
            # Trial events
            AdaptyEventType.TRIAL_STARTED: TrialEventProcessor(),
            AdaptyEventType.TRIAL_CONVERTED: TrialEventProcessor(),
            AdaptyEventType.TRIAL_EXPIRED: TrialEventProcessor(),
            AdaptyEventType.TRIAL_RENEWAL_CANCELLED: TrialEventProcessor(),
            AdaptyEventType.TRIAL_RENEWAL_REACTIVATED: TrialEventProcessor(),
            
            # Purchase events
            AdaptyEventType.NON_SUBSCRIPTION_PURCHASE: PurchaseEventProcessor(),
            AdaptyEventType.NON_SUBSCRIPTION_PURCHASE_REFUNDED: PurchaseEventProcessor(),
            
            # Billing events
            AdaptyEventType.BILLING_ISSUE_DETECTED: BillingEventProcessor(),
            AdaptyEventType.ENTERED_GRACE_PERIOD: BillingEventProcessor(),
            AdaptyEventType.SUBSCRIPTION_REFUNDED: BillingEventProcessor(),
            AdaptyEventType.SUBSCRIPTION_PAUSED: BillingEventProcessor(),
            
            # Access events
            AdaptyEventType.ACCESS_LEVEL_UPDATED: AccessEventProcessor(),
        }
    
    async def __execute__(
        self: Self,
        request: ProcessAdaptyEventV2Request,
    ) -> BaseUseCaseResponse[ProcessAdaptyEventV2Response]:
        """
        Process Adapty event with enhanced validation and error handling.
        
        Args:
            request: The event processing request
            
        Returns:
            Processing response with detailed results
        """
        start_time = time.time()
        processed_event = None
        
        try:
            # Step 1: Validate event
            await self._validate_event(request)
            
            # Step 2: Check for duplicates
            await self._check_deduplication(request)
            
            # Step 3: Route and process event
            processed_event = await self._route_and_process_event(request)
            
            # Step 4: Mark as processed for deduplication
            processing_result = {
                "action_taken": processed_event.action_taken,
                "tier_before": processed_event.tier_before.value if processed_event.tier_before else None,
                "tier_after": processed_event.tier_after.value if processed_event.tier_after else None,
                "package_added": package_code(processed_event.package_added) if processed_event.package_added else None,
                "warnings": processed_event.metadata.warnings,
                "errors": processed_event.metadata.errors
            }
            await self.deduplication_service.mark_as_processed(request.event, processing_result)
            if request.event_type in (
                AdaptyEventType.SUBSCRIPTION_STARTED,
                AdaptyEventType.SUBSCRIPTION_RENEWED,
                AdaptyEventType.ACCESS_LEVEL_UPDATED,
                AdaptyEventType.NON_SUBSCRIPTION_PURCHASE,
                AdaptyEventType.TRIAL_CONVERTED,
            ) and not is_premium_trial_transaction(request.event.event_properties.transaction_id):
                # A partner's premium trial is no purchase: it earns a referrer nothing.
                await self._apply_referral_logic(request)
            await self._record_partner_sale(request)

            # Step 5: Send notifications
            await self._send_notifications(request, processed_event)
            
            # Step 6: Calculate processing time
            processing_time_ms = (time.time() - start_time) * 1000
            processed_event.set_processing_duration(processing_time_ms)
            
            # Step 7: Create response
            response = self._create_response(request, processed_event, processing_time_ms)
            
            return BaseUseCaseResponse(response)
            
        except UserNotFoundError as e:
            # User not found in database - log but don't fail webhook
            # This prevents Adapty retries for users that don't exist
            processing_time_ms = (time.time() - start_time) * 1000

            response = ProcessAdaptyEventV2Response(
                success=True,  # Return success to prevent Adapty retries
                event_id=request.event_id,
                user_id=str(request.user_id),
                event_type=request.event_type.value,
                action_taken=f"User not found - event logged but not processed",
                processing_time_ms=processing_time_ms
            )
            response.add_warning(f"User {request.user_id} not found in database - webhook acknowledged but no action taken")

            # Send notification about missing user
            await self._send_user_not_found_notification(request)

            return BaseUseCaseResponse(response)

        except (ValidationError, DeduplicationError) as e:
            # These are expected errors - return structured response
            response = ProcessAdaptyEventV2Response(
                success=False,
                event_id=request.event_id,
                user_id=str(request.user_id),
                event_type=request.event_type.value,
                action_taken=f"Error: {str(e)}",
                processing_time_ms=(time.time() - start_time) * 1000
            )
            response.add_warning(str(e))

            # Still send error notification
            await self._send_error_notification(request, e)

            return BaseUseCaseResponse(response)
            
        except Exception as e:
            # Unexpected errors
            processing_time_ms = (time.time() - start_time) * 1000
            
            # Create error response
            response = ProcessAdaptyEventV2Response(
                success=False,
                event_id=request.event_id,
                user_id=str(request.user_id),
                event_type=request.event_type.value,
                action_taken=f"Unexpected error: {str(e)}",
                processing_time_ms=processing_time_ms
            )
            
            # Send error notification
            await self._send_error_notification(request, e)
            
            # Re-raise for upstream error handling
            raise ApplicationError(
                status=500,
                message=f"Failed to process Adapty event {request.event_id}: {str(e)}"
            )
    
    async def _validate_event(self, request: ProcessAdaptyEventV2Request) -> None:
        """Validate the event."""
        # Basic validation
        EventValidator.validate_and_raise(request.event)
        
        # Check if event type is processable
        if not EventValidator.is_processable_event(request.event):
            raise ValidationError(
                status=400,
                message=f"Event type {request.event_type.value} is not processable"
            )
    
    async def _check_deduplication(self, request: ProcessAdaptyEventV2Request) -> None:
        """Check for duplicate events."""
        await self.deduplication_service.check_and_mark_duplicate(request.event)
    
    async def _route_and_process_event(self, request: ProcessAdaptyEventV2Request) -> ProcessedEvent:
        """Route event to appropriate processor."""
        processor = self.event_processors.get(request.event_type)
        
        if not processor:
            raise ApplicationError(
                status=500,
                message=f"No processor found for event type {request.event_type.value}"
            )
        
        return await processor.process(request)

    async def _apply_referral_logic(self, request: ProcessAdaptyEventV2Request) -> None:
        service = ReferralService()
        referral_record: ReferralRecord | None = await service.get_referral_record_by_referred_id(user_id=request.user_id)

        if not referral_record:
            return

        if referral_record.referrer_package_id is None:
            referrer_reward = PackageID.RECURRENT_MEDIUM
            await service.store_deferred_reward(referrer_record=referral_record, referrer_reward=referrer_reward)
            referral_record.mark_completed()
            await service.update_refferal_record(referral_record)
    
    async def _record_partner_sale(self, request: ProcessAdaptyEventV2Request) -> None:
        """A payment or refund of an account that entered a partner's promo code is that partner's (docs/PARTNERS.md).

        A failure does not fail the webhook (its tier is processed): it is alerted with the event to replay.
        """
        partner_request = partner_sale_request(request)
        if partner_request is None:
            return
        response = await RecordPartnerSaleUseCase().execute(partner_request)
        if response.has_errors():
            await alert(logger, "PARTNER_SALE_NOT_RECORDED", f"{request.event_type.value} {request.event_id}",
                        error=f"{type(response.get_error()).__name__}: {response.get_error()}")

    async def _send_notifications(
        self, 
        request: ProcessAdaptyEventV2Request, 
        processed_event: ProcessedEvent
    ) -> None:
        """Send enhanced notifications."""
        try:
            # Create notification message
            message_parts = [
                "🔄 Adapty Event v2 Processed:",
                f"Event ID: {processed_event.event_id}",
                f"User ID: {processed_event.user_id}",
                f"Event Type: {processed_event.event_type.value}",
                f"Action: {processed_event.action_taken}",
            ]
            
            # Add tier change info
            if processed_event.tier_before and processed_event.tier_after:
                message_parts.append(
                    f"Tier: {processed_event.tier_before.name} → {processed_event.tier_after.name}"
                )
            
            # Add package info
            if processed_event.package_added:
                package_action = "added as new" if processed_event.package_as_new else "extended"
                message_parts.append(f"Package: {processed_event.package_added.name} ({package_action})")
            
            # Add vendor product info
            if processed_event.vendor_product_id:
                message_parts.append(f"Product: {processed_event.vendor_product_id}")
            
            # Add subscription expiration
            if processed_event.subscription_expires_at:
                expires_str = processed_event.subscription_expires_at.isoformat()
                message_parts.append(f"Expires: {expires_str}")
            
            # Add processing time
            if processed_event.metadata.processing_duration_ms:
                message_parts.append(f"Processing: {processed_event.metadata.processing_duration_ms:.1f}ms")
            
            # Add warnings
            if processed_event.metadata.warnings:
                message_parts.append("⚠️ Warnings:")
                for warning in processed_event.metadata.warnings:
                    message_parts.append(f"  • {warning}")
            
            # Add errors
            if processed_event.metadata.errors:
                message_parts.append("❌ Errors:")
                for error in processed_event.metadata.errors:
                    message_parts.append(f"  • {error}")
            
            notification_message = "\n".join(message_parts)
            await get_herald().send_server_event(notification_message)
            
        except Exception as e:
            # Don't fail processing for notification errors
            logger.warning("Failed to send notification (%s)", type(e).__name__)
    
    async def _send_user_not_found_notification(
        self,
        request: ProcessAdaptyEventV2Request
    ) -> None:
        """Send notification for missing user webhooks."""
        try:
            message = (
                f"⚠️ Adapty Event v2 - User Not Found:\n"
                f"Event ID: {request.event_id}\n"
                f"User ID: {request.user_id}\n"
                f"Event Type: {request.event_type.value}\n"
                f"Store: {request.store or 'N/A'}\n"
                f"Product: {request.vendor_product_id or 'N/A'}\n"
                f"Action: Webhook acknowledged but not processed"
            )

            await get_herald().send_server_event(message)

        except Exception as e:
            # Don't fail processing for notification errors
            logger.warning("Failed to send user not found notification (%s)", type(e).__name__)

    async def _send_error_notification(
        self,
        request: ProcessAdaptyEventV2Request,
        error: Exception
    ) -> None:
        """Send error notification."""
        try:
            message = (
                f"❌ Adapty Event v2 Processing Error:\n"
                f"Event ID: {request.event_id}\n"
                f"User ID: {request.user_id}\n"
                f"Event Type: {request.event_type.value}\n"
                f"Error: {str(error)}\n"
                f"Error Type: {type(error).__name__}"
            )

            if hasattr(error, 'status'):
                message += f"\nStatus Code: {error.status}"

            await get_herald().send_server_event(message)

        except Exception as e:
            # Don't fail processing for notification errors
            logger.warning("Failed to send error notification (%s)", type(e).__name__)
    
    def _create_response(
        self, 
        request: ProcessAdaptyEventV2Request, 
        processed_event: ProcessedEvent,
        processing_time_ms: float
    ) -> ProcessAdaptyEventV2Response:
        """Create response from processed event."""
        response = ProcessAdaptyEventV2Response(
            success=True,
            event_id=processed_event.event_id,
            user_id=str(processed_event.user_id),
            event_type=processed_event.event_type.value,
            action_taken=processed_event.action_taken,
            processing_time_ms=processing_time_ms
        )
        
        # Set tier change info
        if processed_event.tier_before and processed_event.tier_after:
            response.set_tier_change(
                before=processed_event.tier_before,
                after=processed_event.tier_after
            )
        
        # Set package change info  
        if processed_event.package_added:
            response.set_package_change(
                package_id=processed_event.package_added,
                as_new=processed_event.package_as_new or False,
                previous_limit=None,  # Would need to be tracked in processed_event
                new_limit=None        # Would need to be tracked in processed_event
            )
        
        # Add warnings
        if processed_event.metadata.warnings:
            for warning in processed_event.metadata.warnings:
                response.add_warning(warning)
        
        # Add metadata
        response.metadata = {
            "correlation_id": processed_event.metadata.correlation_id,
            "retry_count": processed_event.metadata.retry_count,
            "processed_at": processed_event.metadata.processed_at.isoformat(),
            "errors": processed_event.metadata.errors
        }
        
        return response