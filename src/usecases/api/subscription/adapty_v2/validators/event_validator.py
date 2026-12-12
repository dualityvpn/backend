from datetime import datetime, UTC
from typing import Optional, List
from uuid import UUID
from adapters.adapty.event import EventModel, AdaptyEventType
from model.traffic.package import PackageID
from duality_config.catalog import InstalledConfig
from sdk.usecase.use_case import ApplicationError


class ValidationError(ApplicationError):
    """Validation error for Adapty events."""
    pass


class EventValidator:
    """Validates Adapty events for processing."""
    
    REQUIRED_SUBSCRIPTION_EVENTS = {
        AdaptyEventType.SUBSCRIPTION_STARTED,
        AdaptyEventType.SUBSCRIPTION_RENEWED,
        AdaptyEventType.TRIAL_CONVERTED,
        AdaptyEventType.TRIAL_STARTED
    }
    
    EXPIRATION_EVENTS = {
        AdaptyEventType.SUBSCRIPTION_EXPIRED,
        AdaptyEventType.TRIAL_EXPIRED
    }
    
    PURCHASE_EVENTS = {
        AdaptyEventType.NON_SUBSCRIPTION_PURCHASE
    }
    
    @classmethod
    def validate_event(cls, event: EventModel) -> List[str]:
        """
        Validate an Adapty event and return list of validation errors.
        
        Args:
            event: The event to validate
            
        Returns:
            List of validation error messages (empty if valid)
        """
        errors = []
        
        # Basic required fields
        if not event.customer_user_id:
            errors.append("customer_user_id is required")
        else:
            try:
                UUID(event.customer_user_id)
            except ValueError:
                errors.append("customer_user_id must be a valid UUID")
        
        if not event.event_type:
            errors.append("event_type is required")
        
        if not event.event_properties:
            errors.append("event_properties is required")
            return errors  # Can't validate further without properties
        
        if not event.event_properties.profile_event_id:
            errors.append("profile_event_id is required for deduplication")
        
        # Event-specific validation
        errors.extend(cls._validate_event_specific(event))
        
        return errors
    
    @classmethod
    def _validate_event_specific(cls, event: EventModel) -> List[str]:
        """Validate event-specific requirements."""
        errors = []
        event_type = event.event_type
        props = event.event_properties
        
        # Subscription events need expiration dates
        if event_type in cls.REQUIRED_SUBSCRIPTION_EVENTS:
            if not props.subscription_expires_at:
                errors.append(f"subscription_expires_at is required for {event_type.value}")
            # Note: Past expiration dates are allowed - the processor handles them gracefully
            # by downgrading the user instead of activating the subscription
        
        # Purchase events need product ID and store
        if event_type in cls.PURCHASE_EVENTS:
            if not props.vendor_product_id:
                errors.append(f"vendor_product_id is required for {event_type.value}")
            if not props.store:
                errors.append(f"store is required for {event_type.value}")

            # Validate product can be resolved in product catalog
            if props.vendor_product_id and props.store:
                product = InstalledConfig.catalog().resolve_product(
                    vendor_product_id=props.vendor_product_id,
                    store=props.store,
                    base_plan_id=props.base_plan_id
                )
                if not product:
                    errors.append(
                        f"Unknown product: vendor_product_id='{props.vendor_product_id}', "
                        f"store='{props.store}'"
                    )

        return errors
    
    @classmethod
    def validate_and_raise(cls, event: EventModel) -> None:
        """
        Validate event and raise ValidationError if invalid.
        
        Args:
            event: The event to validate
            
        Raises:
            ValidationError: If the event is invalid
        """
        errors = cls.validate_event(event)
        if errors:
            raise ValidationError(
                status=400,
                message=f"Event validation failed: {'; '.join(errors)}"
            )
    
    @classmethod
    def is_processable_event(cls, event: EventModel) -> bool:
        """
        Check if this event type should be processed.
        
        Args:
            event: The event to check
            
        Returns:
            True if the event should be processed
        """
        # Process all known event types
        known_events = (
            cls.REQUIRED_SUBSCRIPTION_EVENTS | 
            cls.EXPIRATION_EVENTS | 
            cls.PURCHASE_EVENTS |
            {
                AdaptyEventType.SUBSCRIPTION_RENEWAL_CANCELLED,
                AdaptyEventType.SUBSCRIPTION_RENEWAL_REACTIVATED,
                AdaptyEventType.TRIAL_RENEWAL_CANCELLED,
                AdaptyEventType.TRIAL_RENEWAL_REACTIVATED,
                AdaptyEventType.SUBSCRIPTION_REFUNDED,
                AdaptyEventType.NON_SUBSCRIPTION_PURCHASE_REFUNDED,
                AdaptyEventType.BILLING_ISSUE_DETECTED,
                AdaptyEventType.ENTERED_GRACE_PERIOD,
                AdaptyEventType.ACCESS_LEVEL_UPDATED
            }
        )
        
        return event.event_type in known_events