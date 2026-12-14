"""A code's uses are taken in one atomic write: concurrent applications never exceed max_uses.

Regression: process_referral incremented current_uses on the code it had read and wrote the
whole document back, so two users applying the last use at once both got it.
"""
import asyncio
from contextlib import contextmanager
from datetime import datetime, UTC, timedelta
from typing import Iterator
from uuid import uuid4

import pytest

from model.referral import CampaignUsage, CodeType, ReferralCode, ReferralCodeState, ReferralRecord
from model.traffic.package import PackageID
from sdk.repository.mongo import MongoRepository
from tests.fakes.mongo import FakeDatabase
from usecases.api.referral.exceptions import ReferralCodeExpiredOrLimitReached
from usecases.api.referral.service import ReferralService

BASE = "usecases.api.referral.base"


@contextmanager
def referral_database() -> Iterator[FakeDatabase]:
    """The referral collections in memory, behind the real repository."""
    database = FakeDatabase()
    with pytest.MonkeyPatch.context() as patch:
        for name, model in (
            ("get_referral_code_storage", ReferralCode),
            ("get_referral_record_storage", ReferralRecord),
            ("get_campaign_usage_storage", CampaignUsage),
        ):
            patch.setattr(f"{BASE}.{name}", lambda model=model: MongoRepository(gateway=database, instance=model))
        yield database


def promo_code(max_uses: int) -> ReferralCode:
    return ReferralCode(
        code=f"PROMO{uuid4().hex[:6].upper()}",
        referrer_id=uuid4(),
        code_type=CodeType.PROMO_CODE,
        campaign_id=None,
        referred_package_id=PackageID.SMALL,
        max_uses=max_uses,
        expires_at=datetime.now(UTC) + timedelta(days=1),
    )


def user_code() -> ReferralCode:
    return ReferralCode(
        code=f"REF{uuid4().hex[:6].upper()}",
        referrer_id=uuid4(),
        code_type=CodeType.USER_REFERRAL,
        referrer_package_id=PackageID.SMALL,
        referred_package_id=PackageID.SMALL,
        max_uses=1,
    )


async def apply_concurrently(code: ReferralCode, users: int) -> list[ReferralRecord | BaseException]:
    """Each user applies the code as each request read it: an own copy of the stored code."""
    service = ReferralService()
    return await asyncio.gather(
        *(service.process_referral(code.model_copy(), uuid4()) for _ in range(users)),
        return_exceptions=True,
    )


def stored_code(database: FakeDatabase, code: ReferralCode) -> ReferralCode:
    (document,) = [doc for doc in database[ReferralCode.identity()].docs if doc["uuid"] == str(code.uuid)]
    return ReferralCode.model_validate(document)


@pytest.mark.asyncio
async def test_the_single_use_of_a_user_code_goes_to_one_of_two_concurrent_users():
    code = user_code()
    with referral_database() as database:
        await database[ReferralCode.identity()].insert_one(code.serialize())

        results = await apply_concurrently(code, users=2)

        records = [result for result in results if isinstance(result, ReferralRecord)]
        refused = [result for result in results if isinstance(result, ReferralCodeExpiredOrLimitReached)]
        assert (len(records), len(refused)) == (1, 1)
        assert len(database[ReferralRecord.identity()].docs) == 1
        stored = stored_code(database, code)
        assert stored.current_uses == 1
        assert stored.state == ReferralCodeState.COMPLETED
        assert stored.is_active is False


@pytest.mark.asyncio
async def test_concurrent_applications_of_a_promo_code_take_exactly_its_uses():
    code = promo_code(max_uses=3)
    with referral_database() as database:
        await database[ReferralCode.identity()].insert_one(code.serialize())

        results = await apply_concurrently(code, users=5)

        assert sum(isinstance(result, ReferralRecord) for result in results) == 3
        assert sum(isinstance(result, ReferralCodeExpiredOrLimitReached) for result in results) == 2
        assert len(database[ReferralRecord.identity()].docs) == 3
        stored = stored_code(database, code)
        assert stored.current_uses == 3
        assert stored.state == ReferralCodeState.COMPLETED


@pytest.mark.asyncio
async def test_a_code_with_uses_left_stays_active():
    code = promo_code(max_uses=3)
    with referral_database() as database:
        await database[ReferralCode.identity()].insert_one(code.serialize())

        await ReferralService().process_referral(code, uuid4())

        stored = stored_code(database, code)
        assert stored.current_uses == 1
        assert stored.state == ReferralCodeState.ACTIVE
        assert stored.is_active is True
        assert code.current_uses == 1


@pytest.mark.asyncio
async def test_a_completed_code_is_refused_without_a_record():
    code = user_code()
    code.mark_as_completed()
    with referral_database() as database:
        await database[ReferralCode.identity()].insert_one(code.serialize())

        with pytest.raises(ReferralCodeExpiredOrLimitReached):
            await ReferralService().process_referral(code, uuid4())

        assert database[ReferralRecord.identity()].docs == []
