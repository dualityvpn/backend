"""Zeroing one client's traffic counters on an xray_duality node."""
from unittest.mock import patch
from uuid import uuid4

import httpx
import pytest

from adapters.vpn_server import xrayduality
from tests.telegram.telegram_fakes import make_server


def adapter_with(handler):
    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    return patch.object(xrayduality, "_get_shared_client", return_value=client)


@pytest.mark.asyncio
async def test_the_reset_names_one_client_and_no_other():
    user_id = uuid4()
    seen: list[httpx.Request] = []

    def node(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={"stats": []})

    with adapter_with(node):
        adapter = xrayduality.VPNXRAYDualityAdapter(server=make_server(True))
        assert await adapter._reset_traffic(user_id) is True

    (request,) = seen
    assert request.url.path.endswith("/api/v1/stats/query")
    assert dict(request.url.params) == {"pattern": f"user>>>{user_id}>>>traffic", "reset": "true"}


@pytest.mark.asyncio
@pytest.mark.parametrize("status,done", [(200, True), (500, False), (401, False)])
async def test_a_refusing_node_is_reported_as_not_reset(status, done):
    with adapter_with(lambda request: httpx.Response(status)):
        adapter = xrayduality.VPNXRAYDualityAdapter(server=make_server(True))
        assert await adapter._reset_traffic(uuid4()) is done


@pytest.mark.asyncio
async def test_an_unreachable_node_raises_for_the_retry():
    def unreachable(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("no route")

    with adapter_with(unreachable):
        adapter = xrayduality.VPNXRAYDualityAdapter(server=make_server(True))
        with pytest.raises(xrayduality.ResetStatsException):
            await adapter._reset_traffic(uuid4())
