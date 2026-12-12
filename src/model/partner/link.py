"""
A partner's tracked links: one per placement (a video, a post), each a page of its own on the site,
/r/<CODE>/<slug>, whose clicks are counted and whose Telegram button carries the link to the customer bot.
"""
import hashlib
import re
import secrets
from datetime import UTC, datetime
from uuid import UUID, uuid4

from pydantic import Field

from sdk.domain import BaseDomain

# A slug: lower-case letters and digits without the ones read alike (i l o 0 1).
LINK_SLUG_ALPHABET = "abcdefghjkmnpqrstuvwxyz23456789"
LINK_SLUG_LENGTH = 5
LINK_SLUG = re.compile(rf"^[{LINK_SLUG_ALPHABET}]{{{LINK_SLUG_LENGTH}}}$")
# Slugs tried for a new link before giving up (a slug is unique per campaign).
LINK_SLUG_ATTEMPTS = 10
LINK_NAME_MAX_LENGTH = 60
# Links a partner can have at once; an archived link does not count.
MAX_ACTIVE_LINKS = 50
# Between the code and the slug in the customer bot's start parameter (t.me/<bot>?start=<CODE>-<slug>).
LINK_START_SEPARATOR = "-"


class LinkNameNotValid(ValueError):
    """The text is no name of a link: blank, or longer than LINK_NAME_MAX_LENGTH."""


class PartnerLink(BaseDomain):
    """A tracked link of a partner campaign: its slug, the partner's name for it and its clicks."""

    @classmethod
    def identity(cls) -> str:
        return "partner_links"

    uuid: UUID = Field(default_factory=uuid4)
    campaign_id: str
    slug: str = Field(description="LINK_SLUG_LENGTH symbols of LINK_SLUG_ALPHABET; unique in the campaign")
    name: str = Field(description="What the partner calls it, such as \"YouTube video 12 Dec\"")
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    clicks: int = Field(default=0, description="Visits of its page counted (rate-limited); no visitor is stored")
    archived_at: datetime | None = Field(default=None, description="When the partner removed it; None: active")


class PartnerLinkEntry(BaseDomain):
    """An account entered the campaign's code through a link: its page's Telegram button, in the customer bot."""

    @classmethod
    def identity(cls) -> str:
        return "partner_link_entries"

    link_id: UUID
    campaign_id: str
    user_id: UUID
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


def normalized_link_name(text: str) -> str:
    """``text`` trimmed, inner whitespace one space. LinkNameNotValid when blank or too long."""
    name = " ".join(text.split())
    if not name or len(name) > LINK_NAME_MAX_LENGTH:
        raise LinkNameNotValid()
    return name


def random_slug() -> str:
    return "".join(secrets.choice(LINK_SLUG_ALPHABET) for _ in range(LINK_SLUG_LENGTH))


def is_link_slug(text: str) -> bool:
    return LINK_SLUG.match(text) is not None


def link_url(site_url: str, code: str, slug: str) -> str:
    """The page of a link: the site's /r/<CODE>/<slug>."""
    return f"{site_url.rstrip('/')}/r/{code}/{slug}"


def link_start_param(code: str, slug: str) -> str:
    """The customer bot's start parameter of a link: the code, LINK_START_SEPARATOR, the slug."""
    return f"{code}{LINK_START_SEPARATOR}{slug}"


def split_link_start_param(param: str) -> tuple[str, str] | None:
    """The code and slug of a link's start parameter; None when the text does not end in a separator and a slug."""
    code, separator, slug = param.rpartition(LINK_START_SEPARATOR)
    if not separator or not code or not is_link_slug(slug):
        return None
    return code, slug


def link_counter_key(code: str, slug: str) -> str:
    """The click cap's counter of one link page: a digest, so any text a visitor sends makes a key of one size."""
    return hashlib.sha256(f"{code.upper()}/{slug}".encode()).hexdigest()[:32]
