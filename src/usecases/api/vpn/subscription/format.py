"""Which body a subscription request gets: base64 trojan:// links, or full xray JSON configs (docs/TELEGRAM.md)."""
import re
from enum import Enum
from typing import NamedTuple


class SubscriptionFormat(Enum):
    LINKS = "links"
    XRAY_JSON = "xray_json"


# Values of ?format=
REQUESTED_FORMATS: dict[str, SubscriptionFormat] = {
    "json": SubscriptionFormat.XRAY_JSON,
    "xray-json": SubscriptionFormat.XRAY_JSON,
    "v2ray-json": SubscriptionFormat.XRAY_JSON,
    "links": SubscriptionFormat.LINKS,
    "base64": SubscriptionFormat.LINKS,
    "v2ray": SubscriptionFormat.LINKS,
}

class XrayJsonClient(NamedTuple):
    """An Xray-core client that takes a JSON array of full configs, from ``minimum`` on (None: every version)."""
    user_agent: re.Pattern
    minimum: tuple[int, ...] | None


# User-Agents of the Xray-core clients that read a JSON array, with the first version that does.
XRAY_JSON_CLIENTS: tuple[XrayJsonClient, ...] = (
    XrayJsonClient(re.compile(r"^Happ/(\d+(?:\.\d+)*)"), (1, 63, 1)),
    XrayJsonClient(re.compile(r"^v2rayNG/(\d+(?:\.\d+)*)"), (1, 8, 29)),
    XrayJsonClient(re.compile(r"^v2rayN/(\d+(?:\.\d+)*)"), (6, 40)),
    XrayJsonClient(re.compile(r"^[Ss]treisand"), None),
)


def _version(text: str) -> tuple[int, ...]:
    return tuple(int(part) for part in text.split("."))


def format_for_user_agent(user_agent: str | None) -> SubscriptionFormat:
    """XRAY_JSON for a recognised Xray-core client that is new enough, LINKS for everything else."""
    for client in XRAY_JSON_CLIENTS:
        match = client.user_agent.match(user_agent or "")
        if not match:
            continue
        if client.minimum is None or _version(match.group(1)) >= client.minimum:
            return SubscriptionFormat.XRAY_JSON
        return SubscriptionFormat.LINKS
    return SubscriptionFormat.LINKS


def resolve_format(requested: str | None, user_agent: str | None) -> SubscriptionFormat:
    """
    Args:
        requested: Value of the ``format`` query parameter, if any
        user_agent: The client's User-Agent header

    Returns:
        The explicitly requested format when it is a known one, otherwise the
        format the client is known to take
    """
    explicit = REQUESTED_FORMATS.get((requested or "").strip().lower())
    return explicit or format_for_user_agent(user_agent)
