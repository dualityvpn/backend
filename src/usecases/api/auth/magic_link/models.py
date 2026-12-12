from datetime import datetime
from uuid import UUID
from pydantic import BaseModel, Field


class MagicLinkTokenData(BaseModel):
    """Data stored in Redis for magic link tokens."""
    user_id: UUID = Field(description="User UUID")
    fingerprint: str = Field(description="Device fingerprint")
    created_at: datetime = Field(description="Token creation timestamp")
    used: bool = Field(default=False, description="Whether token has been used")
