"""
GET /v1/admin/user/by-email/{email}: an address without an active account is a 404.

The lookup returns None for it; the endpoint used to read `.uuid` from that and
answered 500 (Sentry USER-API-PROD-3G, 12 Oct 2026).
"""
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
from uuid import uuid4

import pytest
from fastapi import HTTPException


from application.web.endpoints.admin import get_user_by_email

LOOKUP = "usecases.api.auth.base.BaseAuthUseCase.find_user_by_email"


@pytest.mark.asyncio
async def test_no_active_account_is_a_404():
    with patch(LOOKUP, new=AsyncMock(return_value=None)):
        with pytest.raises(HTTPException) as raised:
            await get_user_by_email(email="nobody@example.com", _=None)
    assert raised.value.status_code == 404


@pytest.mark.asyncio
async def test_a_failing_lookup_is_not_answered_as_no_account():
    with patch(LOOKUP, new=AsyncMock(side_effect=RuntimeError("storage"))):
        with pytest.raises(RuntimeError):
            await get_user_by_email(email="nobody@example.com", _=None)


@pytest.mark.asyncio
async def test_an_account_is_returned_with_its_uuid_and_tier():
    uid = uuid4()
    user = SimpleNamespace(uuid=uid, email="a@example.com", tier=None)
    with patch(LOOKUP, new=AsyncMock(return_value=user)):
        response = await get_user_by_email(email="a@example.com", _=None)
    assert json.loads(response.body) == {
        "uuid": str(uid), "email": "a@example.com", "tier": None, "is_premium": False}
