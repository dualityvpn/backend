"""
sdk/settings: switches named in `BOOLEAN_SETTINGS` reach the code as real booleans.

Vault returns a value with the type it was stored with, so a switch can arrive as
the string "false", which is truthy. Nothing here talks to Vault.
"""
from unittest.mock import MagicMock

import pytest


from sdk.settings import SettingMetaclass, parse_boolean
from sdk.settings import settings as settings_module
from settings import Settings

STORED_VALUES = [
    (True, True), ("true", True), ("True", True), ("TRUE", True), ("1", True), ("yes", True), (" Yes ", True),
    (False, False), ("false", False), ("False", False), ("0", False), ("no", False), ("", False),
    (None, False), ("off", False), ("enabled", False), (1, False), (0, False), (["true"], False),
]


def _settings_class(**attrs):
    return SettingMetaclass("Settings", (), dict(attrs))


@pytest.fixture
def vault(monkeypatch):
    """Vault answering with the given secrets; returns the dict to fill."""
    secrets = {}
    response = MagicMock(status_code=200)
    response.json.return_value = {"data": {"data": secrets, "metadata": {"version": 7}}}
    monkeypatch.setenv("VAULT_URL", "http://vault.test:8200")
    monkeypatch.setattr(settings_module.httpx, "get", MagicMock(return_value=response))
    return secrets


class TestParseBoolean:

    @pytest.mark.parametrize("value,expected", STORED_VALUES)
    def test_only_true_and_its_three_spellings_are_true(self, value, expected):
        assert parse_boolean(value) is expected


class TestBooleanSettings:

    @pytest.mark.parametrize("value,expected", STORED_VALUES)
    def test_declared_switch_from_vault_is_a_real_boolean(self, vault, value, expected):
        vault["FEATURE_ENABLED"] = value
        settings = _settings_class(BOOLEAN_SETTINGS=("FEATURE_ENABLED",), FEATURE_ENABLED=False)
        assert settings.FEATURE_ENABLED is expected

    def test_declared_switch_missing_everywhere_is_off(self, vault):
        assert _settings_class(BOOLEAN_SETTINGS=("FEATURE_ENABLED",)).FEATURE_ENABLED is False

    def test_declared_switch_keeps_its_default_without_vault(self, monkeypatch):
        monkeypatch.delenv("VAULT_URL", raising=False)
        settings = _settings_class(BOOLEAN_SETTINGS=("ON", "OFF"), ON=True, OFF=False)
        assert settings.ON is True and settings.OFF is False

    def test_a_setting_that_is_not_declared_is_left_as_stored(self, vault):
        vault.update(OTHER_ENABLED="false", NAME="yes", LIMIT=1)
        settings = _settings_class(BOOLEAN_SETTINGS=("FEATURE_ENABLED",), OTHER_ENABLED=False)
        assert (settings.OTHER_ENABLED, settings.NAME, settings.LIMIT) == ("false", "yes", 1)


class TestUserApiSettings:

    def test_adapty_profile_sync_is_a_declared_switch_and_off_by_default(self):
        assert "ADAPTY_PROFILE_SYNC_ENABLED" in Settings.BOOLEAN_SETTINGS
        assert Settings.ADAPTY_PROFILE_SYNC_ENABLED is False

    def test_an_integer_setting_survives_a_missing_value_and_a_string_from_vault(self):
        from sdk.settings import parse_integer
        assert "TELEGRAM_INIT_DATA_MAX_AGE" in Settings.INTEGER_SETTINGS
        assert parse_integer(None, 3600) == 3600
        assert parse_integer("7200", 3600) == 7200
        assert parse_integer("soon", 3600) == 3600


class TestListSettings:

    @pytest.mark.parametrize("stored, expected", [
        (["a.example.com", "b.example.com"], ["a.example.com", "b.example.com"]),
        ("a.example.com, b.example.com", ["a.example.com", "b.example.com"]),
        ("a.example.com", ["a.example.com"]),
        ("", []), (None, []), ([], []), (["a.example.com", " "], ["a.example.com"]), (5, []),
    ])
    def test_a_declared_list_from_vault_is_a_list_of_strings(self, vault, stored, expected):
        vault["HOSTS"] = stored

        assert _settings_class(LIST_SETTINGS=("HOSTS",), HOSTS=[]).HOSTS == expected

    def test_a_declared_list_missing_everywhere_is_empty(self, vault):
        assert _settings_class(LIST_SETTINGS=("HOSTS",)).HOSTS == []

    def test_the_hosts_reached_outside_the_tunnel_are_declared_lists_and_empty_by_default(self):
        assert {"VPN_DIRECT_DOMAINS", "VPN_DIRECT_DOMAIN_SUFFIXES"} <= set(Settings.LIST_SETTINGS)
        assert Settings.VPN_DIRECT_DOMAINS == [] and Settings.VPN_DIRECT_DOMAIN_SUFFIXES == []
