"""Secrets every deployment has to set itself.

They have no usable default: the code is public, so a default would be a password anyone can
read. The web application calls ``require_secrets`` when it starts and does not come up while one
of them is missing.
"""
from settings import Settings

REQUIRED_SECRETS = ("JWT_SECRET", "MANAGEMENT_USER", "MANAGEMENT_PASSWORD", "DISCOVERY_KEY")
# What earlier versions shipped as defaults, and the usual "fill me in" markers.
PLACEHOLDERS = ("change_me", "changeme", "discovery_key_change_me")


def is_set(value: object) -> bool:
    return isinstance(value, str) and bool(value.strip()) and value.strip().lower() not in PLACEHOLDERS


def unset_secrets() -> list[str]:
    """The required secrets that are empty or still a placeholder."""
    return [f"{name} is not set" for name in REQUIRED_SECRETS if not is_set(getattr(Settings, name, ""))]


def require_secrets() -> None:
    problems = unset_secrets()
    if problems:
        raise RuntimeError(
            "Refusing to start: " + "; ".join(problems)
            + ". Set them in Vault or in src/.settings.toml (see selfhost/settings.example.toml)."
        )
