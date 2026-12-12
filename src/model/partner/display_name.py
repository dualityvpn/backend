"""The name a partner shows his followers: "<name> recommends Duality VPN" on the site's /r/<code> page."""
import re

DISPLAY_NAME_MIN_LENGTH = 2
DISPLAY_NAME_MAX_LENGTH = 32
# Letters and digits of any script, spaces and . _ - ' (a channel name, a nickname, "Anna K.").
DISPLAY_NAME_CHARACTERS = re.compile(r"^[\w .'-]+$")
# Text that reads as an address: a scheme, "www." or a dot right before letters ("anna.com"). The page shows the name
# as text, so an address would only send the follower elsewhere.
ADDRESS_LIKE = re.compile(r"://|www\.|\.[^\W\d_]", re.IGNORECASE)


class DisplayNameNotValid(ValueError):
    """The text is no display name: its length, a character outside the allowed ones, or an address."""


def normalized_display_name(text: str | None) -> str | None:
    """
    ``text`` as a partner's display name: trimmed, inner runs of whitespace made one space. None when nothing is
    left (the name is cleared). DisplayNameNotValid when it is not DISPLAY_NAME_MIN_LENGTH to DISPLAY_NAME_MAX_LENGTH
    long, has a character other than letters, digits, spaces and . _ - ', or reads as an address.
    """
    if text is None:
        return None
    name = " ".join(text.split())
    if not name:
        return None
    if not DISPLAY_NAME_MIN_LENGTH <= len(name) <= DISPLAY_NAME_MAX_LENGTH:
        raise DisplayNameNotValid("length")
    if not DISPLAY_NAME_CHARACTERS.match(name) or ADDRESS_LIKE.search(name):
        raise DisplayNameNotValid("characters")
    return name
