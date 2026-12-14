"""The operators' herald bot is optional: a deployment without it must still serve requests."""
import pytest

from adapters.telegram import herald
from settings import Settings


@pytest.mark.asyncio
async def test_a_switched_off_herald_needs_no_token(monkeypatch):
    monkeypatch.setattr(Settings, "TELEGRAM_HERALD_ENABLED", False)
    monkeypatch.setattr(Settings, "TELEGRAM_HERALD_TOKEN", "change_me")  # the default, not a bot token

    silent = herald.get_herald()

    assert isinstance(silent, herald.SilentHerald)
    assert await silent.send_server_event("user registered") is None
    assert await silent.close() is None
