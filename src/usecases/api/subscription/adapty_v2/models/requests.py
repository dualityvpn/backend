from uuid import UUID
from datetime import datetime
from pydantic import Field, field_validator
from typing import Optional
from sdk.usecase import BaseUseCaseRequest
from adapters.adapty.event import EventModel, AdaptyEventType


class ProcessAdaptyEventV2Request(BaseUseCaseRequest):
    """Enhanced request model for Adapty event processing with validation."""
    
    event: EventModel = Field(..., description="The Adapty event to process")
    idempotency_key: Optional[str] = Field(None, description="Optional idempotency key for duplicate prevention")
    correlation_id: Optional[str] = Field(None, description="Optional correlation ID for tracking")
    
    @field_validator('event')
    @classmethod
    def validate_event(cls, v):
        if not v.customer_user_id:
            raise ValueError("customer_user_id is required")
        
        if not v.event_type:
            raise ValueError("event_type is required")
            
        if not v.event_properties:
            raise ValueError("event_properties is required")
            
        return v
    
    @property
    def user_id(self) -> UUID:
        """Get the user UUID from the event."""
        return UUID(self.event.customer_user_id)
    
    @property
    def event_id(self) -> str:
        """Get unique event identifier for deduplication."""
        return self.event.event_properties.profile_event_id
    
    @property
    def event_type(self) -> AdaptyEventType:
        """Get the event type."""
        return self.event.event_type
    
    @property
    def vendor_product_id(self) -> Optional[str]:
        """Get the vendor product ID if available."""
        return self.event.event_properties.vendor_product_id

    @property
    def store(self) -> Optional[str]:
        """Get the store identifier (app_store, play_store, stripe)."""
        return self.event.event_properties.store

    @property
    def base_plan_id(self) -> Optional[str]:
        """Get the base plan ID (Stripe price ID or Google Play base plan)."""
        return self.event.event_properties.base_plan_id

    @property
    def subscription_expires_at(self) -> Optional[datetime]:
        """Get subscription expiration date if available."""
        return self.event.event_properties.subscription_expires_at

    @property
    def is_lifetime(self) -> bool:
        """Check if this is a lifetime purchase."""
        return bool(self.event.event_properties.is_lifetime)

    @property
    def access_level_id(self) -> Optional[str]:
        """Get the access level ID."""
        return self.event.event_properties.access_level_id