"""The code a partner who signs up in the customer bot gets, and the link he shares it with."""
import re
import secrets
from collections.abc import Iterator

from model.referral import CODE_ALPHABET
from model.voucher import normalized_voucher_key

# The customer bot's /start parameter that signs the sender up as a partner (t.me/<bot>?start=partner).
SIGNUP_START = "partner"
# The length of a code made of random symbols, and how many of them are tried before giving up.
RANDOM_CODE_LENGTH = 7
RANDOM_CODE_ATTEMPTS = 10
# How many accounts may enter a partner's code: the most a promo code takes.
PARTNER_CODE_MAX_USES = 100_000
# A Telegram username that is used as the code as it is: letters and digits only, a letter first, 4 to 12 long.
USERNAME_CODE = re.compile(r"^[A-Za-z][A-Za-z0-9]{3,11}$")
# What a code in a link (/start <code>, /r/<code>) may look like: the form of every promo and referral code.
LINKED_CODE = re.compile(r"^[A-Za-z0-9_-]{3,50}$")


def is_linked_code(text: str) -> bool:
    """
    ``text`` has the form of a promo or referral code a link can carry (the bot reads the partner deep links
    before); a voucher key is sold to one buyer and never comes in a link.
    """
    return bool(LINKED_CODE.match(text)) and normalized_voucher_key(text) is None


def username_code(username: str | None) -> str | None:
    """
    The Telegram username as a code: upper case, when it is letters and digits only, 4 to 12 long, a letter first,
    not of the partner deep links and not of the form of a voucher key. None otherwise.
    """
    if not username or not USERNAME_CODE.match(username):
        return None
    code = username.upper()
    if code.startswith(SIGNUP_START.upper()) or normalized_voucher_key(code) is not None:
        return None
    return code


def random_code() -> str:
    """RANDOM_CODE_LENGTH symbols of the referral alphabet (never of the form of a 16-symbol voucher key)."""
    return "".join(secrets.choice(CODE_ALPHABET) for _ in range(RANDOM_CODE_LENGTH))


def code_candidates(username: str | None) -> Iterator[str]:
    """The codes tried for a new partner, in order: his username when it makes one, then random ones."""
    from_username = username_code(username)
    if from_username:
        yield from_username
    for _ in range(RANDOM_CODE_ATTEMPTS):
        yield random_code()


def campaign_of_code(prefix: str, code: str) -> str:
    """The partner campaign of a self-signed-up partner's code: the partners' prefix and the code, lower case."""
    return f"{prefix}{code.lower()}"


def share_link(site_url: str, code: str) -> str:
    """The link a partner shares: the site's /r/<code> page, which shows the code and the download buttons."""
    return f"{site_url.rstrip('/')}/r/{code}"
