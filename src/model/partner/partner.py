"""A partner: the account a partner campaign belongs to, and the operators' invites that bind a campaign in the bot."""
import hashlib
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

from pydantic import Field

from sdk.domain import BaseDomain

from .wallet import is_evm_address

# An invite binds the campaign for this long after it is made.
INVITE_LIFETIME = timedelta(days=7)
# The customer bot's /start parameter of an invite: this prefix, then the token.
INVITE_START_PREFIX = "partner_"


def invite_token_hash(token: str) -> str:
    """What is stored of an invite's token: its SHA-256, hex. The token itself is only in the link."""
    return hashlib.sha256(token.encode()).hexdigest()


class PartnerInvite(BaseDomain):
    """A one-time link an operator made to bind a partner campaign to the account of the Telegram user who opens it."""

    @classmethod
    def identity(cls) -> str:
        return "partner_invites"

    uuid: UUID = Field(default_factory=uuid4)
    campaign_id: str
    token_hash: str = Field(description="invite_token_hash of the token in the link")
    created_by: str = Field(description="Telegram username of the operator who made it")
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    expires_ts: int = Field(description="Unix time after which it binds nothing")
    used_ts: int | None = Field(default=None, description="Unix time it was used; None: unused")


class Partner(BaseDomain):
    """
    A partner campaign and the account it belongs to, with the payout wallet the partner set. One per campaign and
    one per account. The account is the partner's identity; its Telegram id, when it has one, is where the customer
    bot tells the partner of his payouts.
    """

    @classmethod
    def identity(cls) -> str:
        return "partners"

    campaign_id: str
    user_id: UUID | None = Field(default=None, description="The partner's account; None: a campaign bound in the "
                                                           "customer bot before partners were accounts, claimed by "
                                                           "the account of its Telegram id at its first use")
    telegram_id: int | None = Field(default=None, description="The Telegram login of the partner's account; None: "
                                                              "the account has none, the bot tells him nothing")
    language_code: str | None = Field(default=None, description="The language of the partner's messages")
    invite_id: UUID | None = Field(default=None, description="The invite that bound it; None: the partner signed up "
                                                             "by himself (site or customer bot)")
    bound_at: datetime
    wallet: str | None = Field(default=None, description="The address the partner set: USDC on Polygon (PoS), or a "
                                                         "USDT TRC-20 one set before payouts moved to Polygon; "
                                                         "None: not set")
    wallet_set_at: datetime | None = None
    display_name: str | None = Field(default=None, description="The name the follower page shows (\"<name> "
                                                               "recommends\"); None: the page names nobody")

    @property
    def payout_wallet(self) -> str | None:
        """
        The address payouts go to: the stored one when it is a USDC (Polygon PoS) address. A TRC-20 address kept
        from the time payouts were in USDT on Tron is never paid to; until the partner sets a new one there is none.
        """
        return self.wallet if self.wallet is not None and is_evm_address(self.wallet) else None

    @property
    def wallet_outdated(self) -> bool:
        """The partner set a wallet, but not one payouts can go to (a TRC-20 address): he has to set a new one."""
        return self.wallet is not None and self.payout_wallet is None
