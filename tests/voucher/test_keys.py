"""Voucher keys: random, unambiguous, typed in any case with or without dashes."""
from datetime import UTC, datetime

import pytest

from model.voucher import (
    KEY_ALPHABET, KEY_LENGTH, displayed_voucher_key, new_voucher_key, normalized_voucher_key,
)
from sdk.datetimes import add_months


def test_a_key_is_drawn_from_the_unambiguous_alphabet():
    key = new_voucher_key()
    assert len(key) == KEY_LENGTH
    assert set(key) <= set(KEY_ALPHABET)
    assert not set("01OI") & set(KEY_ALPHABET)


def test_keys_do_not_repeat():
    assert len({new_voucher_key() for _ in range(5000)}) == 5000


def test_a_key_is_shown_in_groups_of_four():
    key = new_voucher_key()
    shown = displayed_voucher_key(key)
    assert shown.count("-") == 3 and shown.replace("-", "") == key


def test_a_typed_key_is_matched_in_any_case_with_or_without_dashes_and_spaces():
    key = new_voucher_key()
    typed = f" {displayed_voucher_key(key).lower()} ".replace("-", " - ", 1)
    assert normalized_voucher_key(typed) == key


@pytest.mark.parametrize("typed", ["", "ABCD-EFGH-JKLM", "ABCD-EFGH-JKLM-NPQRS", "ABCD-EFGH-JKLM-NPQ0",
                                   "ABCD-EFGH-JKLM-NPQ.", "ABCD.*", "^ABCDEFGHJKLMNPQ$"])
def test_what_cannot_be_a_key_is_refused_before_any_lookup(typed):
    assert normalized_voucher_key(typed) is None


@pytest.mark.parametrize("start,months,end", [
    (datetime(2027, 1, 31, 12, tzinfo=UTC), 1, datetime(2027, 2, 28, 12, tzinfo=UTC)),
    (datetime(2028, 1, 31, tzinfo=UTC), 1, datetime(2028, 2, 29, tzinfo=UTC)),
    (datetime(2026, 12, 8, tzinfo=UTC), 1, datetime(2027, 1, 8, tzinfo=UTC)),
    (datetime(2026, 8, 31, tzinfo=UTC), 6, datetime(2027, 2, 28, tzinfo=UTC)),
    (datetime(2026, 12, 8, tzinfo=UTC), 12, datetime(2027, 12, 8, tzinfo=UTC)),
])
def test_a_period_of_months_ends_on_the_same_day_of_the_month_or_the_last_one(start, months, end):
    assert add_months(start, months) == end
