from settings import Settings


def public_host() -> str:
    """The public host of this environment's API (CONFIRMATION_BASE_URL, else APP_DOMAIN)."""
    return str(Settings.CONFIRMATION_BASE_URL or Settings.APP_DOMAIN)


def public_base_url() -> str:
    """Scheme and host public URLs of the API are built with: SUBSCRIPTION_BASE_URL, else https:// + public_host()."""
    if Settings.SUBSCRIPTION_BASE_URL:
        return str(Settings.SUBSCRIPTION_BASE_URL).rstrip("/")
    return f"https://{public_host()}"
