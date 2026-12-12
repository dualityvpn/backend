"""Which requests get a VPN configuration chained through the bridges."""
from settings import Settings


def is_bridged_country(country_code: str | None) -> bool:
    """Whether a request from ``country_code`` (by geo-IP) is bridged: a country of ``VPN_BRIDGE_COUNTRIES``."""
    if not country_code:
        return False
    return country_code.lower() in {country.lower() for country in Settings.VPN_BRIDGE_COUNTRIES}
