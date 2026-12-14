"""Removing a credential from an xray_duality node."""
from unittest.mock import patch
from uuid import uuid4

import httpx
import pytest

from adapters.vpn_server import xrayduality
from tests.telegram.telegram_fakes import make_server


@pytest.mark.asyncio
@pytest.mark.parametrize("status,revoked", [(200, True), (204, True), (404, True), (500, False)])
async def test_a_node_that_does_not_know_the_user_counts_as_revoked(status, revoked):
    server = make_server(True)
    client = httpx.AsyncClient(transport=httpx.MockTransport(lambda request: httpx.Response(status)))
    with patch.object(xrayduality, "_get_shared_client", return_value=client):
        adapter = xrayduality.VPNXRAYDualityAdapter(server=server)
        assert await adapter._revoke_access_request(uuid4()) is revoked
