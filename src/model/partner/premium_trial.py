"""
The premium trial a partner's code gives its follower, or a person's referral code the account that entered it: one
per account and device, ever (docs/PARTNERS.md).
"""
from datetime import datetime
from uuid import UUID

from pydantic import Field

from sdk.domain import BaseDomain

# Adapty knows a premium trial under this prefix and the account's id: one transaction per account, so a retry
# registers the same period again instead of a second one. It is no voucher's id (32 hex digits).
PREMIUM_TRIAL_TRANSACTION_PREFIX = "partner-trial-"


def premium_trial_transaction_id(user_id: UUID) -> str:
    """The id Adapty knows the account's premium trial under."""
    return PREMIUM_TRIAL_TRANSACTION_PREFIX + user_id.hex


def is_premium_trial_transaction(transaction_id: str | None) -> bool:
    """The Adapty transaction is a premium trial (no purchase: nobody paid for it)."""
    return bool(transaction_id) and transaction_id.startswith(PREMIUM_TRIAL_TRANSACTION_PREFIX)


class FollowerPremiumTrial(BaseDomain):
    """
    The subscription period an account was given free for entering a partner's code or a person's referral code.
    Written before the period is registered with Adapty (a claim: the unique indexes on ``user_id`` and on
    ``device_ids`` let one of two at once through) and removed when Adapty refuses it.
    """

    @classmethod
    def identity(cls) -> str:
        return "partner_premium_trials"

    user_id: UUID
    campaign_id: str | None = Field(description="The partner campaign whose code gave it; None: a person's "
                                                "referral code")
    product_id: str = Field(description="Config product id of the subscription the period is of")
    transaction_id: str = Field(description="premium_trial_transaction_id of the account")
    device_ids: list[str] = Field(default_factory=list, description="The account's device ids when it was given")
    granted_at: datetime
    access_until: datetime = Field(description="The end of the period, as Adapty reported it")
