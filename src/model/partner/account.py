"""Which partner, if any, an account belongs to: decided once, at the account's first paid purchase."""
from datetime import UTC, datetime
from uuid import UUID

from pydantic import Field

from sdk.domain import BaseDomain


class PartnerAccount(BaseDomain):
    """
    The attribution of a paying account. Written at its first paid purchase and never changed: every later payment
    of the account is its campaign's, or no partner's when ``campaign_id`` is None.
    """

    @classmethod
    def identity(cls) -> str:
        return "partner_accounts"

    user_id: UUID
    campaign_id: str | None = Field(description="The partner campaign; None: the account is no partner's")
    referral_record_id: UUID | None = Field(description="The code entry it is attributed by")
    first_paid_at: datetime = Field(description="When the payment that decided it happened")
    first_transaction_id: str
    decided_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
