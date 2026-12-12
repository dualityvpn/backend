from uuid import UUID
from pydantic import BaseModel
from .constants import MagicLinkConstants


class GenerateMagicLinkRequest(BaseModel):
    user_id: UUID
    fingerprint: str = MagicLinkConstants.DEFAULT_FINGERPRINT


class VerifyMagicLinkRequest(BaseModel):
    magic_token: str
