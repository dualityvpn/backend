"""A partner's acceptance of the Partner Terms: which version, when and where. Append-only (docs/PARTNERS.md)."""
from datetime import datetime
from enum import StrEnum
from uuid import UUID

from pydantic import Field

from sdk.domain import BaseDomain

# The longest User-Agent header kept with an acceptance; a longer one is cut.
USER_AGENT_MAX_LENGTH = 512


class TermsChannel(StrEnum):
    """Where the partner accepted the terms."""
    WEB = "web"
    BOT = "bot"


class PartnerTermsAcceptance(BaseDomain):
    """
    One acceptance of a version of the Partner Terms (``partners.termsVersion`` of the catalogue) by a partner's
    account: written when the account signs up with it or accepts a newer version later, never changed or removed.
    """

    @classmethod
    def identity(cls) -> str:
        return "partner_terms_acceptances"

    user_id: UUID
    campaign_id: str = Field(description="The account's partner campaign")
    terms_version: str = Field(description="The version accepted, e.g. \"1.0\"")
    accepted_at: datetime
    channel: TermsChannel
    client_ip: str | None = Field(default=None, description="The address the request came from (web only)")
    user_agent: str | None = Field(default=None, description="The User-Agent header of the request (web only)")
