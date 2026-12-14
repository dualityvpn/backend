"""Regression tests: a referral code lookup matches the code literally.

The code string went into a Mongo $regex unescaped, so input such as ".*" or
"........" matched someone else's code (single-use codes and promo codes).
"""

import re

import pytest
from unittest.mock import AsyncMock, patch

from usecases.api.referral.base import BaseReferralUseCase


def lookup_pattern(storage) -> re.Pattern:
    """Compile the $regex the lookup sent to storage, with its options."""
    query = storage.get_single.call_args.kwargs["spec"].build_query()["code"]
    return re.compile(query["$regex"], re.IGNORECASE if "i" in query["$options"] else 0)


def capture_spec():
    """Patch the referral code storage and return it to inspect the query."""
    storage = AsyncMock()
    storage.get_single = AsyncMock(return_value=None)
    return storage, patch(
        'usecases.api.referral.base.get_referral_code_storage',
        return_value=storage
    )


@pytest.mark.asyncio
class TestFindReferralCodeByCode:
    """Test cases for find_referral_code_by_code."""

    @pytest.mark.parametrize("code", [".*", "........", "AB23CD45|.*", "[A-Z2-9]{8}"])
    async def test_metacharacters_do_not_match_other_codes(self, code):
        """Regex metacharacters in the input match only themselves."""
        storage, patcher = capture_spec()

        with patcher:
            await BaseReferralUseCase.find_referral_code_by_code(code)

        pattern = lookup_pattern(storage)
        assert not pattern.search("AB23CD45")
        assert pattern.fullmatch(code)

    async def test_plain_code_matches_case_insensitively(self):
        """An ordinary code still matches regardless of case."""
        storage, patcher = capture_spec()

        with patcher:
            await BaseReferralUseCase.find_referral_code_by_code("ab23cd45")

        pattern = lookup_pattern(storage)
        assert pattern.fullmatch("AB23CD45")
