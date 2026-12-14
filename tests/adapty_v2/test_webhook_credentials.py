"""Adapty's webhooks are let in by an HTTP basic auth pair that only the deployment knows."""

import pytest
from fastapi import HTTPException
from fastapi.security import HTTPBasicCredentials


from application.web.endpoints.payments import validate_auth
from settings import Settings


def test_the_code_ships_no_webhook_pair():
    assert Settings.ADAPTY == {"username": "", "password": ""}


def test_an_unset_pair_lets_nobody_in(monkeypatch):
    monkeypatch.setattr(Settings, "ADAPTY", {"username": "", "password": ""})
    with pytest.raises(HTTPException) as refused:
        validate_auth(HTTPBasicCredentials(username="", password=""))
    assert refused.value.status_code == 401


def test_the_configured_pair_is_let_in_and_another_is_not(monkeypatch):
    monkeypatch.setattr(Settings, "ADAPTY", {"username": "adapty-hooks", "password": "a-long-random-password"})

    assert validate_auth(HTTPBasicCredentials(username="adapty-hooks", password="a-long-random-password"))
    with pytest.raises(HTTPException):
        validate_auth(HTTPBasicCredentials(username="adapty-hooks", password="wrong"))
