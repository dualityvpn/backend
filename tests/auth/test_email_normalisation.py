"""Sign up checks the email; sign up, login and password restore use it trimmed and lowercased.

Login and restore never check the format: an existing account's address must keep working.
"""

import pytest
from pydantic import ValidationError


from usecases.api.auth.login.request import LoginRequest
from usecases.api.auth.restore.request import RestorePasswordRequest
from usecases.api.auth.signup.request import SignUpRequest

TYPED_EMAIL = "  User.Name+Tag@Example.COM \n"
STORED_EMAIL = "user.name+tag@example.com"


def signup_request(email: str) -> SignUpRequest:
    return SignUpRequest(
        email=email,
        password="Signup-pass-1",
        is_accepted_tos=True,
        is_accepted_privacy_policy=True,
    )


class TestSignUpEmail:

    def test_email_is_trimmed_and_lowercased(self):
        assert signup_request(TYPED_EMAIL).email == STORED_EMAIL

    def test_invalid_email_is_a_validation_error(self):
        with pytest.raises(ValidationError):
            signup_request("not-an-email")


class TestLoginEmail:

    def test_email_is_trimmed_and_lowercased(self):
        assert LoginRequest(email=TYPED_EMAIL, password="x").email == STORED_EMAIL

    def test_format_is_not_checked(self):
        assert LoginRequest(email=" TG1@Telegram.Invalid ", password="x").email == "tg1@telegram.invalid"


class TestRestoreEmail:

    def test_email_is_trimmed_and_lowercased(self):
        assert RestorePasswordRequest(email=TYPED_EMAIL).email == STORED_EMAIL

    def test_format_is_not_checked(self):
        assert RestorePasswordRequest(email="user@localhost").email == "user@localhost"
