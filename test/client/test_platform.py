"""The /v1/client endpoints refuse a platform name they do not know, so every client's name is listed."""
import pytest
from pydantic import TypeAdapter, ValidationError

from usecases.api.client.platform import Platform

# What each client sends as `platform`: the Flutter apps send Dart's Platform.operatingSystem.
CLIENT_PLATFORM_NAMES = ("ios", "mac", "android", "oculus", "windows", "router")


@pytest.mark.parametrize("name", CLIENT_PLATFORM_NAMES)
def test_a_client_platform_name_is_accepted(name: str):
    assert TypeAdapter(Platform).validate_python(name).value == name


def test_an_unknown_platform_name_is_refused():
    with pytest.raises(ValidationError):
        TypeAdapter(Platform).validate_python("plan9")
