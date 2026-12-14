"""
The app named by `/.well-known/apple-app-site-association` is the one the push
settings name (APNS `team_id` and `topic`); nothing is listed while they are empty.
"""
import pytest

from application.web.endpoints.wellknown import AppleAppIds
from settings import Settings


@pytest.mark.parametrize("apns, expected", [
    ({"team_id": "TEAM123456", "topic": "com.example.vpn"}, ["TEAM123456.com.example.vpn"]),
    ({"team_id": "", "topic": "com.example.vpn"}, []),
    ({"team_id": "TEAM123456", "topic": ""}, []),
    ({}, []),
    (None, []),
])
def test_the_app_id_comes_from_the_push_settings(monkeypatch: pytest.MonkeyPatch, apns: dict | None,
                                                 expected: list[str]) -> None:
    monkeypatch.setattr(Settings, "APNS", apns, raising=False)
    assert AppleAppIds.configured() == expected
