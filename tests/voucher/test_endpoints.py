"""The voucher endpoints: the admin ones behind the admin credential, redemption behind a user token and a limit."""
from decimal import Decimal
from unittest.mock import AsyncMock, patch
from uuid import uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from application.web.endpoints import admin as admin_endpoints
from application.web.endpoints import voucher as voucher_endpoints
from model.voucher import new_voucher_key
from settings import Settings
from tests.fakes.catalog import BASIC_YEAR
from tests.voucher.vouchers import stored_account, voucher_database
from usecases.api.auth.base import BaseAuthUseCase
from usecases.api.voucher.exceptions import VoucherKeyNotFound

ADMIN = (Settings.MANAGEMENT_USER, Settings.MANAGEMENT_PASSWORD)


class CountingRedis:
    """The rate limiter's counter script: INCR with a lifetime."""

    def __init__(self):
        self.counts: dict[str, int] = {}

    async def eval(self, script, numkeys, key, window):
        self.counts[key] = self.counts.get(key, 0) + 1
        return [self.counts[key], window]


@pytest.fixture
def client() -> TestClient:
    app = FastAPI()
    app.include_router(admin_endpoints.router_v1)
    app.include_router(voucher_endpoints.router_v1)
    return TestClient(app)


def user_token(user_id) -> dict:
    token = BaseAuthUseCase.create_access_token(user_id, scopes=BaseAuthUseCase().user_granted_scopes)
    return {"Authorization": f"Bearer {token}"}


class TestAdminEndpoints:

    @pytest.mark.parametrize("method,path,body", [
        ("post", "/v1/admin/voucher/batch", {"product_id": BASIC_YEAR.id, "count": 1, "reseller": "shop-1",
                                             "wholesale_price": "4.50"}),
        ("get", "/v1/admin/voucher/batch/list", None),
        ("post", f"/v1/admin/voucher/batch/{uuid4()}/revoke", None),
        ("post", "/v1/admin/voucher/key/revoke", {"key": "ABCD-EFGH-JKLM-NPQR"}),
    ])
    def test_every_admin_voucher_endpoint_needs_the_admin_credential(self, client, method, path, body):
        with patch.object(admin_endpoints.CreateVoucherBatchUseCase, "execute", new=AsyncMock()) as execute:
            assert client.request(method, path, json=body).status_code == 401
            assert client.request(method, path, json=body, auth=("intruder", "guess")).status_code == 401
        execute.assert_not_awaited()

    def test_the_admin_makes_a_batch_and_gets_its_keys(self, client):
        with voucher_database():
            response = client.post("/v1/admin/voucher/batch", auth=ADMIN,
                                   json={"product_id": BASIC_YEAR.id, "count": 3, "reseller": "shop-1",
                                         "wholesale_price": "4.50"})
            listed = client.get("/v1/admin/voucher/batch/list", auth=ADMIN)

        assert response.status_code == 200, response.text
        assert len(response.json()["data"]["keys"]) == 3
        (batch,) = listed.json()["data"]["batches"]
        assert (batch["count"], batch["active"]) == (3, 3)
        assert (Decimal(batch["wholesale_price"]), batch["wholesale_currency"]) == (Decimal("4.50"), "USD")

    def test_a_batch_without_a_wholesale_price_is_refused(self, client):
        with voucher_database():
            response = client.post("/v1/admin/voucher/batch", auth=ADMIN,
                                   json={"product_id": BASIC_YEAR.id, "count": 3, "reseller": "shop-1"})

        assert response.status_code == 422


class TestRedeemEndpoint:

    def test_redemption_needs_a_user_token(self, client):
        assert client.post("/v1/voucher/redeem", json={"key": new_voucher_key()}).status_code in (401, 403)

    def test_attempts_are_limited_per_account_whatever_the_rate_limit_switch_says(self, client):
        redis = CountingRedis()
        limit = Settings.RATE_LIMIT_VOUCHER_REDEEM_REQUESTS
        keys = [new_voucher_key() for _ in range(limit + 1)]
        with voucher_database() as database, \
                patch("sdk.security.rate_limiter.cache_storage", return_value=redis), \
                patch.object(Settings, "RATE_LIMIT_ENABLED", False):
            user_id = stored_account(database)
            statuses = [
                client.post("/v1/voucher/redeem", json={"key": key}, headers=user_token(user_id)).status_code
                for key in keys
            ]
            other_account = client.post("/v1/voucher/redeem", json={"key": keys[0]},
                                        headers=user_token(stored_account(database))).status_code

        assert statuses == [404] * limit + [429]
        assert other_account == 404
        assert redis.counts[f"ratelimit:voucher_redeem:{user_id}"] == limit + 1
        assert not any(key in counter for counter in redis.counts for key in keys)

    def test_an_unknown_key_is_a_404_for_the_account(self, client):
        with voucher_database() as database, \
                patch("sdk.security.rate_limiter.cache_storage", return_value=CountingRedis()):
            response = client.post("/v1/voucher/redeem", json={"key": new_voucher_key()},
                                   headers=user_token(stored_account(database)))

        assert response.status_code == 404
        assert response.json()["errors"][0]["code"] == VoucherKeyNotFound.code
