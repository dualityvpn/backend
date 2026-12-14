"""Tests for CHANGE 2: free-tier enforcement.

When TRAFFIC_DEFAULT_LIMIT_ENABLED is True, free users receive a welcome
grant (once) at signup and a recurring default cap, and usage beyond the cap is
enforced. The amounts and the period are the catalogue's free plan
(`plans.free`: welcomeGb, recurringMb, recurringTtlDays); this module checks the
packages carry exactly those, and the enforcement (exceeded) semantics.
"""

import pytest
from unittest.mock import AsyncMock, patch
from uuid import uuid4
from datetime import timedelta

from model.repr.data import GB, MB
from model.traffic.catalogue import package_factory
from model.traffic.package import PackageID, PackageType
from tests.fakes.catalog import Catalogue

WELCOME_SIZE = int(Catalogue.free_grant().welcome_gb * GB)
DEFAULT_CAP = int(Catalogue.free_grant().recurring_mb * MB)
RESET_PERIOD = timedelta(days=Catalogue.free_grant().recurring_ttl_days)


class TestFreeTierGrantedValues:
    """The welcome and default (free) packages are the catalogue's free plan."""

    def test_welcome_package_is_the_welcome_grant_once(self):
        welcome = package_factory(PackageID.WELCOME)
        assert welcome.size == WELCOME_SIZE
        assert welcome.type == PackageType.CONSUMABLE
        # Consumable, "once": no recurring reset window.
        assert welcome.time_to_live is None
        assert welcome.is_unlimited() is False

    def test_default_package_is_the_recurring_grant_per_period(self):
        default = package_factory(PackageID.DEFAULT)
        assert default.size == DEFAULT_CAP
        assert default.type == PackageType.RECURRING
        assert default.time_to_live == RESET_PERIOD
        assert default.is_recurrent() is True
        assert default.is_unlimited() is False

    def test_default_package_is_the_free_cap(self):
        assert package_factory(PackageID.DEFAULT).id == PackageID.DEFAULT
        assert package_factory(PackageID.DEFAULT).size == DEFAULT_CAP


class TestSettingDefault:
    """The code default (Vault fallback) keeps enforcement OFF.

    Enforcement is a capability that ships disabled; the operator enables it
    deliberately via the production Vault key when ready, so deploying this
    release never auto-suspends existing free users.
    """

    def test_traffic_default_limit_enabled_is_false_by_default(self):
        # Import fresh to read the class attribute default.
        from settings import Settings
        assert Settings.TRAFFIC_DEFAULT_LIMIT_ENABLED is False


@pytest.mark.asyncio
class TestFreeUserIsCappedWhenEnforcementOn:
    """A free user's finite cap is enforced: exceeded() trips past the cap."""

    async def test_exceeded_trips_over_default_cap(self):
        from model.cache.limits import UserLimit

        user_id = uuid4()
        with patch('interfaces.user.base.get_herald', return_value=AsyncMock()), \
             patch('interfaces.user.base.cache_storage', return_value=AsyncMock()):
            from interfaces.user.traffic import UserTrafficInterface
            interface = UserTrafficInterface(user_id=user_id)

        default_cap = DEFAULT_CAP
        stored_limit = UserLimit(user_id=user_id, limit=default_cap)

        with patch('interfaces.user.limit.UserLimit') as MockLimit:
            MockLimit.get = AsyncMock(return_value=stored_limit)

            # Under cap => not exceeded.
            assert await interface.exceeded(default_cap - 1) is False
            # At cap => not exceeded (strictly greater required).
            assert await interface.exceeded(default_cap) is False
            # Over cap => enforced (would suspend).
            assert await interface.exceeded(default_cap + 1) is True

    async def test_no_limit_means_uncapped(self):
        """Sanity: with no UserLimit stored, exceeded() is always False.

        This is the pre-enforcement free-user state (enforcement OFF): the
        behaviour change is that free users now GET a UserLimit at signup.
        """
        user_id = uuid4()
        with patch('interfaces.user.base.get_herald', return_value=AsyncMock()), \
             patch('interfaces.user.base.cache_storage', return_value=AsyncMock()):
            from interfaces.user.traffic import UserTrafficInterface
            interface = UserTrafficInterface(user_id=user_id)

        with patch('interfaces.user.limit.UserLimit') as MockLimit:
            MockLimit.get = AsyncMock(return_value=None)
            assert await interface.exceeded(10_000 * GB) is False
