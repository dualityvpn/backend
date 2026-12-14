"""One field for every code: a typed code is redeemed by the kind whose form it has, and that kind's answer is the answer."""
from datetime import UTC, datetime
from unittest.mock import AsyncMock, patch
from uuid import uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from application.web.endpoints import code as code_endpoints
from model.voucher import new_voucher_key
from sdk.usecase.use_case import BaseUseCaseResponse
from settings import Settings
from tests.voucher.test_endpoints import CountingRedis, user_token
from tests.voucher.vouchers import stored_account, voucher_database
from usecases.api.code.kinds import ReferralCodes, VoucherCodes
from usecases.api.code.models import CodeKind, RedeemCodeRequest, ReferralApplied, VoucherRedeemed
from usecases.api.code.redeem import RedeemCodeUseCase
from usecases.api.referral.exceptions import InvalidReferralCode
from usecases.api.referral.models import ApplyReferralCodeResponse
from usecases.api.voucher.exceptions import VoucherKeyNotFound
from usecases.api.voucher.models import RedeemVoucherResponse

VOUCHER = RedeemVoucherResponse(product_id="basic_yearly", access_level="basic", period_months=12,
                                access_until=datetime(2027, 12, 8, tzinfo=UTC))
REFERRAL = ApplyReferralCodeResponse(success=True, referrer_package_id="SMALL", referred_package_id="SMALL",
                                     referrer_id=str(uuid4()))


def answering(value=None, error=None) -> AsyncMock:
    """A use case's execute answering ``value``, or refusing with ``error``."""
    response = BaseUseCaseResponse(value)
    if error is not None:
        response = BaseUseCaseResponse.build_from_exception(error)
    return AsyncMock(return_value=response)


def use_case(voucher: AsyncMock, referral: AsyncMock) -> RedeemCodeUseCase:
    vouchers, referrals = VoucherCodes(AsyncMock()), ReferralCodes(AsyncMock())
    vouchers.use_case.execute, referrals.use_case.execute = voucher, referral
    return RedeemCodeUseCase(kinds=(vouchers,), fallback=referrals)


class TestKindOfACode:

    @pytest.mark.parametrize("typed", ["ABCD-EFGH-JKLM-NPQR", "abcd efgh jklm npqr", "ABCDEFGHJKLMNPQR"])
    def test_a_code_of_the_key_form_is_a_voucher(self, typed):
        assert isinstance(RedeemCodeUseCase().kind_of(typed), VoucherCodes)

    @pytest.mark.parametrize("typed", ["K7WQ3XPA", "SUMMER2026", "ABCD-EFGH-JKLM-NPQ0", ""])
    def test_any_other_code_is_a_referral_or_promo_code(self, typed):
        assert isinstance(RedeemCodeUseCase().kind_of(typed), ReferralCodes)


class TestRedeemCode:

    @pytest.mark.asyncio
    async def test_a_voucher_key_is_redeemed_by_the_voucher_use_case(self):
        voucher, referral = answering(VOUCHER), answering(REFERRAL)
        user_id = uuid4()

        response = await use_case(voucher, referral).execute(RedeemCodeRequest(user_id=user_id, code="abcd-efgh-jklm-npqr"))

        assert response.value.redeemed == VoucherRedeemed(**VOUCHER.model_dump())
        assert response.value.redeemed.kind == CodeKind.VOUCHER
        (request,), _ = voucher.await_args
        assert (request.user_id, request.key) == (user_id, "abcd-efgh-jklm-npqr")
        referral.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_another_code_is_applied_by_the_referral_use_case(self):
        voucher, referral = answering(VOUCHER), answering(REFERRAL)
        user_id = uuid4()

        response = await use_case(voucher, referral).execute(RedeemCodeRequest(user_id=user_id, code=" K7WQ3XPA "))

        assert response.value.redeemed == ReferralApplied(**REFERRAL.model_dump())
        assert response.value.redeemed.kind == CodeKind.REFERRAL
        (request,), _ = referral.await_args
        assert (request.user_id, request.referral_code, request.referrer_user_id) == (user_id, "K7WQ3XPA", None)
        voucher.assert_not_awaited()

    @pytest.mark.asyncio
    @pytest.mark.parametrize("typed,error", [
        ("ABCD-EFGH-JKLM-NPQR", VoucherKeyNotFound()),
        ("K7WQ3XPA", InvalidReferralCode()),
    ])
    async def test_the_refusal_of_the_kind_is_the_answer(self, typed, error):
        response = await use_case(answering(error=error), answering(error=error)).execute(RedeemCodeRequest(user_id=uuid4(), code=typed))

        assert response.value is None
        (refusal,) = response.errors
        assert (refusal.code, refusal.status) == (error.code, error.status)


class TestRedeemEndpoint:

    @pytest.fixture
    def client(self) -> TestClient:
        app = FastAPI()
        app.include_router(code_endpoints.router_v1)
        return TestClient(app)

    def test_redemption_needs_a_user_token(self, client):
        assert client.post("/v1/code/redeem", json={"code": new_voucher_key()}).status_code in (401, 403)

    def test_an_unknown_voucher_key_is_the_voucher_404(self, client):
        with voucher_database() as database, \
                patch("sdk.security.rate_limiter.cache_storage", return_value=CountingRedis()):
            response = client.post("/v1/code/redeem", json={"code": new_voucher_key()},
                                   headers=user_token(stored_account(database)))

        assert response.status_code == 404
        assert response.json()["errors"][0]["code"] == VoucherKeyNotFound.code

    def test_attempts_count_against_the_voucher_limit_of_the_account(self, client):
        redis = CountingRedis()
        limit = Settings.RATE_LIMIT_VOUCHER_REDEEM_REQUESTS
        with voucher_database() as database, \
                patch("sdk.security.rate_limiter.cache_storage", return_value=redis), \
                patch.object(Settings, "RATE_LIMIT_ENABLED", False):
            user_id = stored_account(database)
            statuses = [client.post("/v1/code/redeem", json={"code": new_voucher_key()},
                                    headers=user_token(user_id)).status_code for _ in range(limit + 1)]

        assert statuses == [404] * limit + [429]
        assert redis.counts[f"ratelimit:voucher_redeem:{user_id}"] == limit + 1
