import os
from pathlib import Path
from tomllib import load
from typing import Any

try:
    import httpx  # type: ignore
except ModuleNotFoundError:
    httpx = None


_TRUE_STRINGS = ("true", "1", "yes")


def parse_integer(value: Any, default: int) -> int:  # noqa: ANN401
    """``value`` as an int (Vault may store it as a string); ``default`` when it is missing or not a number."""
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def parse_boolean(value: Any) -> bool:  # noqa: ANN401
    """
    Read a switch whatever type it was stored with.

    Vault hands settings over as stored, often as strings. Only a real boolean
    True, or the strings "true" / "1" / "yes" in any case, are True; "false",
    "0", "", None and anything else are False.
    """
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        return value.strip().lower() in _TRUE_STRINGS
    return False


def parse_list(value: Any) -> list[str]:  # noqa: ANN401
    """
    Read a list of strings whatever type it was stored with.

    A list is taken as it is; a string is split on commas (how Vault usually holds it);
    anything else is an empty list. Empty items are dropped.
    """
    if isinstance(value, str):
        value = value.split(",")
    if not isinstance(value, (list, tuple, set)):
        return []
    return [str(item).strip() for item in value if str(item).strip()]


class SettingMetaclass(type):
    """
    Builds a settings class from its defaults, Vault and ``.settings.toml``.

    The settings a class names in ``BOOLEAN_SETTINGS`` are read with
    ``parse_boolean``, so the code gets a real bool wherever the value came from;
    those in ``INTEGER_SETTINGS`` with ``parse_integer``, falling back to the
    code default; those in ``LIST_SETTINGS`` with ``parse_list``.
    """

    def __new__(
        mcs: type["SettingMetaclass"],  # noqa: N804
        name: str,
        bases: tuple,
        attrs: dict,
    ) -> "SettingMetaclass":
        vault_url = os.getenv("VAULT_URL", None)
        integer_defaults = {key: attrs.get(key) for key in attrs.get("INTEGER_SETTINGS", ())}

        if vault_url:
            mcs.__load_from_vault(attrs)
        if Path(f"{attrs.get('SETTINGS_ROOT')}/.settings.toml").exists():
            with Path(f"{attrs.get('SETTINGS_ROOT')}/.settings.toml").open(mode="rb") as file:
                data = load(file)
                attrs.update(data)

        for key in attrs.get("BOOLEAN_SETTINGS", ()):
            attrs[key] = parse_boolean(attrs.get(key))
        for key, default in integer_defaults.items():
            attrs[key] = parse_integer(attrs.get(key), default)
        for key in attrs.get("LIST_SETTINGS", ()):
            attrs[key] = parse_list(attrs.get(key))

        return super().__new__(mcs, name, bases, attrs)

    def __getattr__(cls: type["SettingMetaclass"], key: str) -> Any:  # type: ignore # noqa: ANN401
        if key not in cls.__dict__:  # type: ignore
            return None
        return getattr(cls, key, None)

    @classmethod
    def __load_from_vault(mcs: type["SettingMetaclass"], attrs: dict) -> None:  # noqa: N804
        if not httpx:
            raise ValueError("Unable to load settings from vault without [vault] extra")

        api_url = os.getenv("VAULT_URL", "http://vault:8200")
        environment = os.getenv("ENVIRONMENT", "development")
        service_name = attrs.get("SERVICE_NAME", "")
        name_space = attrs.get("NAMESPACE", "")

        url = f"{api_url}/v1/{name_space}/data/{environment}/{service_name}"
        token = os.getenv("VAULT_TOKEN", "")

        response = httpx.get(
            url, headers={"X-Vault-Token": token}, timeout=5,
            # TODO FIX!
            verify=False
        )

        if response.status_code != 200:
            raise Exception(response)

        response_data = response.json()

        settings = response_data.get("data", {}).get("data", {})
        meta = response_data.get("data", {}).get("metadata", {})
        attrs.update({"CONFIG_VERSION": meta.get("version")})

        if settings:
            attrs.update(settings)
