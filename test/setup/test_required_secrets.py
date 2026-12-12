"""The four secrets have no default: the web application must not come up without them."""

import pytest


from application.setup import secrets
from settings import Settings

REAL = {"JWT_SECRET": "a-long-random-signing-secret", "MANAGEMENT_USER": "operator",
        "MANAGEMENT_PASSWORD": "a-long-random-password", "DISCOVERY_KEY": "a-long-random-key"}


@pytest.fixture
def configured(monkeypatch):
    for name, value in REAL.items():
        monkeypatch.setattr(Settings, name, value)


def test_the_code_ships_no_secret():
    import importlib
    import settings as settings_module
    source = open(settings_module.__file__, encoding="utf-8").read()
    for name in secrets.REQUIRED_SECRETS:
        assert f'    {name} = ""' in source, f"{name} must have no default"
    importlib.invalidate_caches()


def test_a_configured_deployment_starts(configured):
    assert secrets.unset_secrets() == []
    secrets.require_secrets()


@pytest.mark.parametrize("name", secrets.REQUIRED_SECRETS)
@pytest.mark.parametrize("value", ["", "   ", "change_me", "CHANGE_ME", "DISCOVERY_KEY_CHANGE_ME", None])
def test_an_empty_or_placeholder_secret_stops_the_start(configured, monkeypatch, name, value):
    monkeypatch.setattr(Settings, name, value)

    assert secrets.unset_secrets() == [f"{name} is not set"]
    with pytest.raises(RuntimeError, match=name):
        secrets.require_secrets()
