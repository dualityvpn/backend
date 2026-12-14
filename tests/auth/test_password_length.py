"""Password length: a chosen password is 8 characters to 72 UTF-8 bytes, checked as a request error.

bcrypt 5 refuses a password over 72 bytes with a ValueError; reaching it from a
request answered 500. A request model's ValidationError is answered 400
(application/web/prepare.py).
"""

import pytest
from pydantic import ValidationError


from model.account import UserAccount
from sdk.security.model import Token
from usecases.api.auth.login.request import LoginRequest
from usecases.api.auth.signup.request import SignUpRequest
from usecases.api.profile.edit.password.request import ChangePasswordRequest

# 25 characters of 3 bytes each: 75 bytes, under the old 72-character limit.
MULTIBYTE_PASSWORD = "€" * 25


def signup_request(password: str) -> SignUpRequest:
    return SignUpRequest(
        email="new@example.com",
        password=password,
        is_accepted_tos=True,
        is_accepted_privacy_policy=True,
    )


def change_password_request(new_password: str) -> ChangePasswordRequest:
    return ChangePasswordRequest(
        token=Token(exp=0, jwt_string="x", scopes=[]),
        password="anything",
        new_password=new_password,
        confirm_password=new_password,
    )


class TestSignUpPassword:

    def test_short_password_is_a_validation_error(self):
        with pytest.raises(ValidationError):
            signup_request("Short-1")

    def test_password_over_72_bytes_is_a_validation_error(self):
        with pytest.raises(ValidationError):
            signup_request("a" * 73)

    def test_multibyte_password_over_72_bytes_is_a_validation_error(self):
        with pytest.raises(ValidationError):
            signup_request(MULTIBYTE_PASSWORD)

    def test_password_of_exactly_72_characters_is_accepted(self):
        request = signup_request("a" * 72)

        user = UserAccount.new(
            email=request.email,
            plain_password=request.password,
            is_accepted_tos=True,
            is_accepted_privacy_policy=True,
            must_complete_challenge=False,
        )
        assert user.is_valid_password("a" * 72)

    def test_password_of_8_characters_is_accepted(self):
        assert signup_request("Eight-ch").password == "Eight-ch"


class TestChangePasswordNewPassword:

    def test_short_new_password_is_a_validation_error(self):
        with pytest.raises(ValidationError):
            change_password_request("Short-1")

    def test_new_password_over_72_bytes_is_a_validation_error(self):
        with pytest.raises(ValidationError):
            change_password_request(MULTIBYTE_PASSWORD)


class TestLoginPassword:

    def test_login_accepts_a_short_password(self):
        assert LoginRequest(email="old@example.com", password="abc").password == "abc"

    def test_password_over_72_bytes_does_not_match_instead_of_raising(self):
        user = UserAccount.new(
            email="old@example.com",
            plain_password="Old-pass-1",
            is_accepted_tos=True,
            is_accepted_privacy_policy=True,
            must_complete_challenge=False,
        )
        assert user.is_valid_password("a" * 100) is False
