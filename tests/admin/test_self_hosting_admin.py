"""What a deployment with no operators' bot and no payment provider needs from the admin API:
a way to create a region (servers register into one) and a way to give a user a plan by hand."""
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest


from model.account.account import ProfileTier
from model.vpn.region import VPNRegion
from sdk.usecase.use_case import ApplicationError
from usecases.api.admin.regions import create as create_module
from usecases.api.admin.regions.create import CreateRegionRequest, CreateRegionUseCase
from usecases.api.admin.users import plan as plan_module
from usecases.api.admin.users.plan import (
    GrantUserPlanRequest,
    GrantUserPlanUseCase,
    RevokeUserPlanRequest,
    RevokeUserPlanUseCase,
)


class FakeRegions:
    def __init__(self, regions=()):
        self.regions = list(regions)

    async def get_single(self, spec):  # noqa: ANN001, ARG002
        return self.regions[0] if self.regions else None

    async def create(self, region):  # noqa: ANN001
        self.regions.append(region)


class FakeTier:
    def __init__(self):
        self.tier = ProfileTier.FREE
        self.access_level_id = None
        self.active_until = None


class FakeUser:
    def __init__(self):
        self.uuid = uuid4()
        self.tier = FakeTier()


@pytest.fixture
def user(monkeypatch):
    account = FakeUser()
    monkeypatch.setattr(plan_module, "_active_user", AsyncMock(return_value=account))
    return account


@pytest.fixture
def packages(monkeypatch):
    handler = AsyncMock()
    monkeypatch.setattr(plan_module, "PackageHandler", lambda user_id: handler)
    return handler


def test_a_country_code_is_two_latin_letters():
    assert CreateRegionRequest(country_code=" de ").country_code == "DE"
    for wrong in ("DEU", "D", "12", "ДЕ"):
        with pytest.raises(ValueError):
            CreateRegionRequest(country_code=wrong)


@pytest.mark.asyncio
async def test_a_region_is_created_available_and_empty(monkeypatch):
    regions = FakeRegions()
    monkeypatch.setattr(create_module, "get_region_storage", lambda: regions)

    response = await CreateRegionUseCase().__execute__(CreateRegionRequest(country_code="nl", is_premium=True))

    region = regions.regions[0]
    assert (region.country_code, region.is_premium, region.is_available, region.servers) == ("NL", True, True, [])
    assert response.value.region_id == region.id


@pytest.mark.asyncio
async def test_a_second_region_of_a_country_is_refused(monkeypatch):
    existing = VPNRegion(id=uuid4(), country_code="NL", is_premium=False, is_available=True, servers=[])
    regions = FakeRegions([existing])
    monkeypatch.setattr(create_module, "get_region_storage", lambda: regions)

    with pytest.raises(ApplicationError) as refused:
        await CreateRegionUseCase().__execute__(CreateRegionRequest(country_code="NL"))

    assert refused.value.status == 409
    assert regions.regions == [existing]


@pytest.mark.asyncio
async def test_a_granted_plan_is_a_subscription_with_an_end_and_unlimited_traffic(monkeypatch, user, packages):
    async def set_user_tier(user, tier, active_until=None, access_level_id=None):  # noqa: ANN001
        user.tier.tier, user.tier.active_until, user.tier.access_level_id = tier, active_until, access_level_id
        return ProfileTier.FREE, tier
    monkeypatch.setattr(plan_module.TierHandler, "set_user_tier", set_user_tier)

    response = await GrantUserPlanUseCase().__execute__(
        GrantUserPlanRequest(user_id=user.uuid, access_level="premium", days=30))

    assert (response.value.tier, response.value.access_level_id) == ("SUBSCRIPTION", "premium")
    lasts = response.value.active_until - datetime.now(UTC)
    assert timedelta(days=29, hours=23) < lasts <= timedelta(days=30)
    packages.set_unlimited.assert_awaited_once()


def test_a_plan_lasts_a_positive_number_of_days():
    with pytest.raises(ValueError):
        GrantUserPlanRequest(user_id=uuid4(), access_level="basic", days=0)


@pytest.mark.asyncio
async def test_a_plan_of_a_level_the_config_does_not_sell_is_refused(user, packages):
    for unknown in ("vip", "free"):
        response = await GrantUserPlanUseCase().execute(
            GrantUserPlanRequest(user_id=user.uuid, access_level=unknown, days=30))

        error = response.get_error()
        assert (error.status, error.message) == (400, "Unknown access level")
    assert user.tier.access_level_id is None
    packages.set_unlimited.assert_not_awaited()


@pytest.mark.asyncio
async def test_a_revoked_plan_is_the_free_tier_with_the_default_package(monkeypatch, user, packages):
    user.tier.tier = ProfileTier.SUBSCRIPTION

    async def downgrade_user(user, tier=ProfileTier.FREE, revoke_lifetime=False):  # noqa: ANN001
        user.tier.tier, user.tier.active_until = tier, None
        return ProfileTier.SUBSCRIPTION, tier
    monkeypatch.setattr(plan_module.TierHandler, "downgrade_user", downgrade_user)

    response = await RevokeUserPlanUseCase().__execute__(RevokeUserPlanRequest(user_id=user.uuid))

    assert response.value.tier == "FREE"
    packages.reset_to_default.assert_awaited_once()


@pytest.mark.asyncio
async def test_a_lifetime_user_keeps_the_package_when_a_revoke_is_refused(monkeypatch, user, packages):
    user.tier.tier = ProfileTier.LIFETIME

    async def downgrade_user(user, tier=ProfileTier.FREE, revoke_lifetime=False):  # noqa: ANN001
        return ProfileTier.LIFETIME, ProfileTier.LIFETIME
    monkeypatch.setattr(plan_module.TierHandler, "downgrade_user", downgrade_user)

    response = await RevokeUserPlanUseCase().__execute__(RevokeUserPlanRequest(user_id=user.uuid))

    assert response.value.tier == "LIFETIME"
    packages.reset_to_default.assert_not_awaited()
