from datetime import datetime
from pydantic import Field
from typing import Optional, Dict, Any
from sdk.usecase import BaseUseCaseResponseData
from model.account.account import ProfileTier
from model.traffic.package import PackageID
from model.traffic.package_code import StoredPackageID


class ProcessAdaptyEventV2Response(BaseUseCaseResponseData):
    """Enhanced response model for Adapty event processing."""
    
    success: bool = Field(default=True, description="Whether the event was processed successfully")
    event_id: str = Field(..., description="The processed event ID")
    user_id: str = Field(..., description="The user ID that was processed")
    event_type: str = Field(..., description="The type of event that was processed")
    
    # Processing results
    action_taken: str = Field(..., description="Description of the action taken")
    user_tier_before: Optional[ProfileTier] = Field(None, description="User tier before processing")
    user_tier_after: Optional[ProfileTier] = Field(None, description="User tier after processing")
    tier_expires_at: Optional[datetime] = Field(None, description="When the tier expires")
    
    # Package management results
    package_added: Optional[StoredPackageID] = Field(None, description="Package that was added")
    package_as_new: Optional[bool] = Field(None, description="Whether package was added as new")
    previous_limit: Optional[int] = Field(None, description="Previous traffic limit")
    new_limit: Optional[int] = Field(None, description="New traffic limit")
    
    # Processing metadata
    processing_time_ms: Optional[float] = Field(None, description="Time taken to process event in milliseconds")
    warnings: Optional[list[str]] = Field(default_factory=list, description="Any warnings during processing")
    metadata: Optional[Dict[str, Any]] = Field(default_factory=dict, description="Additional processing metadata")
    
    def add_warning(self, warning: str) -> None:
        """Add a warning to the response."""
        if self.warnings is None:
            self.warnings = []
        self.warnings.append(warning)
    
    def set_tier_change(self, before: ProfileTier, after: ProfileTier, expires_at: Optional[datetime] = None) -> None:
        """Record a tier change."""
        self.user_tier_before = before
        self.user_tier_after = after
        self.tier_expires_at = expires_at
    
    def set_package_change(self, package_id: PackageID, as_new: bool, previous_limit: Optional[int], new_limit: Optional[int]) -> None:
        """Record a package change."""
        self.package_added = package_id
        self.package_as_new = as_new
        self.previous_limit = previous_limit
        self.new_limit = new_limit