from datetime import datetime
from pydantic import BaseModel, Field
from typing import Optional, Dict, Any
from uuid import UUID
from adapters.adapty.event import AdaptyEventType
from model.account.account import ProfileTier
from model.traffic.package_code import StoredPackageID


class EventMetadata(BaseModel):
    """Metadata for event processing."""
    
    correlation_id: Optional[str] = Field(None, description="Correlation ID for tracking")
    processed_at: datetime = Field(default_factory=datetime.utcnow, description="When the event was processed")  
    processing_duration_ms: Optional[float] = Field(None, description="Processing duration in milliseconds")
    retry_count: int = Field(default=0, description="Number of retry attempts")
    errors: list[str] = Field(default_factory=list, description="Any errors encountered")
    warnings: list[str] = Field(default_factory=list, description="Any warnings generated")


class ProcessedEvent(BaseModel):
    """Internal representation of a processed event."""
    
    # Event identification
    event_id: str = Field(..., description="Unique event identifier")
    event_type: AdaptyEventType = Field(..., description="Type of event")
    user_id: UUID = Field(..., description="User UUID")
    
    # Original event data
    vendor_product_id: Optional[str] = Field(None, description="Vendor product ID")
    subscription_expires_at: Optional[datetime] = Field(None, description="Subscription expiration")
    is_lifetime: bool = Field(default=False, description="Is lifetime purchase")
    access_level_id: Optional[str] = Field(None, description="Access level ID")
    
    # Processing results
    action_taken: str = Field(..., description="Action that was taken")
    tier_before: Optional[ProfileTier] = Field(None, description="Tier before processing")
    tier_after: Optional[ProfileTier] = Field(None, description="Tier after processing")
    package_added: Optional[StoredPackageID] = Field(None, description="Package that was added")
    package_as_new: Optional[bool] = Field(None, description="Whether package was added as new")
    
    # Metadata
    metadata: EventMetadata = Field(default_factory=EventMetadata, description="Processing metadata")
    
    def add_error(self, error: str) -> None:
        """Add an error to the metadata."""
        self.metadata.errors.append(error)
    
    def add_warning(self, warning: str) -> None:
        """Add a warning to the metadata."""
        self.metadata.warnings.append(warning)
    
    def set_processing_duration(self, duration_ms: float) -> None:
        """Set the processing duration."""
        self.metadata.processing_duration_ms = duration_ms
    
    def increment_retry(self) -> None:
        """Increment the retry counter."""
        self.metadata.retry_count += 1