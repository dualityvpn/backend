"""Tests for CHANGE 1: paid subscriptions grant UNLIMITED data.

The Basic and Premium recurring subscription packages
(RECCURENT_BASIC, RECURRENT_MEDIUM, RECURRENT_LARGE) must grant unlimited
traffic. "Unlimited" is represented in the model by a package without a
capacity (`DataPackage.capacity is None`: the catalogue's products with unlimited
data) and enforced by routing such packages through
`UserTrafficInterface.set_unlimited()` (which removes any finite cap), so the
"You exceeded your traffic limit" suspension path can never trigger for
subscribers.
"""

import pytest
from unittest.mock import AsyncMock, patch
from uuid import uuid4

from model.traffic.catalogue import package_factory
from model.traffic.package import PackageID

SUBSCRIPTION_PACKAGE_IDS = [
    PackageID.RECCURENT_BASIC,   # Basic (monthly/annual)
    PackageID.RECURRENT_MEDIUM,  # Premium monthly
    PackageID.RECURRENT_LARGE,   # Premium annual
]

NON_SUBSCRIPTION_PACKAGE_IDS = [
    PackageID.DEFAULT,
    PackageID.WELCOME,
    PackageID.GRACE_PERIOD,
    PackageID.SMALL,
    PackageID.MEDIUM,
    PackageID.LARGE,
]


class TestSubscriptionPackagesAreUnlimited:
    """The model is the source of truth: subscription packages are unlimited."""

    @pytest.mark.parametrize("package_id", SUBSCRIPTION_PACKAGE_IDS)
    def test_subscription_package_is_unlimited(self, package_id):
        package = package_factory(package_id)
        assert package.is_unlimited() is True
        assert package.capacity is None

    @pytest.mark.parametrize("package_id", NON_SUBSCRIPTION_PACKAGE_IDS)
    def test_non_subscription_package_is_not_unlimited(self, package_id):
        package = package_factory(package_id)
        assert package.is_unlimited() is False
        assert package.size > 0

    def test_unlimited_packages_have_no_periodic_reset(self):
        """No cap => nothing to reset or fall back from."""
        for package_id in SUBSCRIPTION_PACKAGE_IDS:
            package = package_factory(package_id)
            assert package.time_to_live is None
            assert package.should_fallback() is False

    def test_readable_reports_unlimited(self):
        package = package_factory(PackageID.RECCURENT_BASIC)
        assert "Unlimited" in package.readable()


def _make_traffic_interface(user_id):
    """Build a real UserTrafficInterface with side-effecting deps stubbed."""
    from interfaces.user.traffic import UserTrafficInterface

    # Avoid constructing the real Telegram herald / cache client at init.
    with patch('interfaces.user.base.get_herald', return_value=AsyncMock()), \
         patch('interfaces.user.base.cache_storage', return_value=AsyncMock()):
        interface = UserTrafficInterface(user_id=user_id)
    # Stub notification / telegram side effects only.
    interface.notify_user = AsyncMock(return_value=True)
    interface.send_telegram = AsyncMock()
    interface._notify_user = AsyncMock()
    interface.set_next_reset = AsyncMock()
    interface.reset_traffic = AsyncMock()
    interface._unsuspend = AsyncMock()
    interface.is_suspended = AsyncMock(return_value=False)
    return interface


@pytest.mark.asyncio
class TestAddPackageBypassesCap:
    """add_package must route unlimited packages through set_unlimited()."""

    async def test_unlimited_package_removes_limit_and_does_not_set_limit(self):
        user_id = uuid4()
        interface = _make_traffic_interface(user_id)
        interface.set_limit = AsyncMock()
        interface.extend_limit = AsyncMock()

        with patch('interfaces.user.limit.UserLimit') as MockLimit:
            MockLimit.remove = AsyncMock()
            MockLimit.get = AsyncMock(return_value=None)

            package = package_factory(PackageID.RECCURENT_BASIC)
            await interface.add_package(package, as_new=True)

            # Unlimited => finite cap is removed, never set/extended.
            MockLimit.remove.assert_awaited()
            interface.set_limit.assert_not_called()
            interface.extend_limit.assert_not_called()
            # next_reset cleared so no scheduled re-cap.
            interface.set_next_reset.assert_awaited_with(None)

    @pytest.mark.parametrize("package_id", SUBSCRIPTION_PACKAGE_IDS)
    async def test_exceeded_is_false_after_unlimited_grant(self, package_id):
        """After granting an unlimited subscription package, exceeded() is False
        for any usage value (no UserLimit stored => cap can never trigger)."""
        user_id = uuid4()
        interface = _make_traffic_interface(user_id)

        with patch('interfaces.user.limit.UserLimit') as MockLimit:
            MockLimit.remove = AsyncMock()
            # After remove(), get() returns None (no limit hash in Redis).
            MockLimit.get = AsyncMock(return_value=None)

            package = package_factory(package_id)
            await interface.add_package(package, as_new=True)

            # A subscriber consuming a huge amount is still not "exceeded".
            huge_usage = 10_000 * 1024 ** 3  # 10 TB
            assert await interface.exceeded(huge_usage) is False


@pytest.mark.asyncio
class TestFiniteConsumablePackagesStillEnforced:
    """Guard: non-unlimited packages keep the finite-cap behaviour."""

    async def test_consumable_package_sets_a_limit(self):
        user_id = uuid4()
        interface = _make_traffic_interface(user_id)
        interface.set_limit = AsyncMock()
        interface.set_unlimited = AsyncMock()
        interface.total_used = AsyncMock(return_value=0)
        interface.current_limit = AsyncMock(return_value=package_factory(PackageID.SMALL).size)

        with patch('interfaces.user.limit.UserLimit') as MockLimit:
            MockLimit.get = AsyncMock(return_value=None)

            package = package_factory(PackageID.SMALL)
            await interface.add_package(package, as_new=True)

            # Finite package: sets a cap, does NOT go unlimited.
            interface.set_limit.assert_awaited_once()
            interface.set_unlimited.assert_not_called()
