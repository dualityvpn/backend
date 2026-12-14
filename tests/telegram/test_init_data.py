"""Telegram Mini App initData validation (sdk.security.telegram)."""
from time import time

import pytest


from sdk.security.telegram import TelegramInitDataError, read_init_data
from tests.telegram.telegram_fakes import BOT_TOKEN, TELEGRAM_ID, make_init_data, sign_init_data

MAX_AGE = 3600


def validate(init_data: str, **kwargs):
    return read_init_data(init_data, kwargs.pop("bot_token", BOT_TOKEN), MAX_AGE, **kwargs).user


def test_data_signed_by_the_bot_gives_its_user():
    user = validate(make_init_data(language_code="ru", username="tester"))
    assert user.id == TELEGRAM_ID
    assert user.language_code == "ru"


def test_the_documented_example_of_the_scheme_is_reproduced():
    """Independent of the test helper: the HMAC chain written out by hand."""
    import hashlib
    import hmac
    fields = {"auth_date": str(int(time())), "user": '{"id":7}'}
    check = f"auth_date={fields['auth_date']}\nuser={fields['user']}"
    secret = hmac.new(b"WebAppData", BOT_TOKEN.encode(), hashlib.sha256).digest()
    signature = hmac.new(secret, check.encode(), hashlib.sha256).hexdigest()
    from urllib.parse import urlencode
    assert validate(urlencode({**fields, "hash": signature})).id == 7


def test_data_signed_by_another_bot_is_refused():
    with pytest.raises(TelegramInitDataError, match="signature"):
        validate(make_init_data(bot_token="999:another-bot"))


def test_a_changed_field_is_refused():
    forged = make_init_data().replace(str(TELEGRAM_ID), str(TELEGRAM_ID + 1))
    with pytest.raises(TelegramInitDataError, match="signature"):
        validate(forged)


def test_an_added_field_is_refused():
    with pytest.raises(TelegramInitDataError, match="signature"):
        validate(make_init_data() + "&start_param=x")


def test_stale_data_is_refused():
    with pytest.raises(TelegramInitDataError, match="too old"):
        validate(make_init_data(auth_date=int(time()) - MAX_AGE - 5))


def test_data_just_inside_the_allowed_age_is_accepted():
    assert validate(make_init_data(auth_date=int(time()) - MAX_AGE + 30)).id == TELEGRAM_ID


def test_data_from_the_future_is_refused():
    with pytest.raises(TelegramInitDataError, match="future"):
        validate(make_init_data(auth_date=int(time()) + 3600))


def test_data_without_a_hash_is_refused():
    with pytest.raises(TelegramInitDataError, match="no hash"):
        validate("auth_date=1&user=%7B%22id%22%3A1%7D")


def test_signed_data_without_auth_date_is_refused():
    with pytest.raises(TelegramInitDataError, match="auth_date"):
        validate(sign_init_data({"user": '{"id":1}'}))


def test_signed_data_without_a_user_is_refused():
    with pytest.raises(TelegramInitDataError, match="no user"):
        validate(sign_init_data({"auth_date": str(int(time()))}))


def test_a_bot_user_is_refused():
    with pytest.raises(TelegramInitDataError, match="not a person"):
        validate(make_init_data(is_bot=True))


def test_a_repeated_field_is_refused():
    with pytest.raises(TelegramInitDataError, match="repeats"):
        validate(make_init_data() + "&auth_date=1")


@pytest.mark.parametrize("garbage", ["", "not a query string", "hash"])
def test_garbage_is_refused(garbage):
    with pytest.raises(TelegramInitDataError):
        validate(garbage)


def test_nothing_validates_without_a_bot_token():
    with pytest.raises(TelegramInitDataError, match="not configured"):
        validate(make_init_data(bot_token=""), bot_token="")


def test_a_non_ascii_hash_is_a_refusal_not_a_crash():
    with pytest.raises(TelegramInitDataError, match="signature"):
        read_init_data("auth_date=1&user=%7B%22id%22%3A1%7D&hash=%D1%8F%D1%8F", BOT_TOKEN, 3600)
