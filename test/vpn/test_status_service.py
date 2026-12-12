"""The status service's answer about the servers' health."""
from uuid import uuid4

import httpx
import pytest

from adapters.status.client import ProxiesAnswer, ProxyStatus, StatusServiceClient, StatusServiceError
from sdk.security.credentials import BasicAuthCredentials

CREDENTIALS = BasicAuthCredentials(username="status-reader", password="a-long-random-password")


def client_answering(handler, credentials: BasicAuthCredentials = CREDENTIALS) -> StatusServiceClient:
    client = StatusServiceClient(base_url="https://vpn.example.org/status", credentials=credentials)
    client._http_client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    return client


def proxy(server_id, online: bool = True) -> dict:
    return {"name": f"de-1:{server_id}", "stableId": "cfg-1", "server": "de-1.example.org",
            "latencyMs": 42, "online": online}


def test_a_proxy_becomes_a_server_status():
    server_id = uuid4()

    status = ProxyStatus.model_validate(proxy(server_id)).server_status()

    assert (status.server_id, status.config_id, status.host, status.latency, status.healthy) == (
        server_id, "cfg-1", "de-1.example.org", 42, True)


def test_a_server_that_is_down_has_no_latency():
    answer = ProxiesAnswer.model_validate({"success": True, "data": [
        {"name": f"de-1:{uuid4()}", "stableId": "cfg-1", "server": None, "latencyMs": None, "online": False}]})

    (status,) = [entry.server_status() for entry in answer.data]

    assert status.healthy is False and status.latency is None and status.is_available is False


@pytest.mark.asyncio
async def test_the_request_carries_the_deployments_credentials():
    seen: list[httpx.Request] = []
    first, second = uuid4(), uuid4()

    def service(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={"success": True, "data": [proxy(first), proxy(second, online=False)]})

    statuses = await client_answering(service).server_statuses()

    (request,) = seen
    assert str(request.url) == "https://vpn.example.org/status/api/v1/proxies"
    assert request.headers["authorization"] == httpx.BasicAuth("status-reader", "a-long-random-password")._auth_header
    assert [(s.server_id, s.healthy) for s in statuses] == [(first, True), (second, False)]


@pytest.mark.asyncio
async def test_without_credentials_the_service_is_not_asked():
    asked: list[httpx.Request] = []
    client = client_answering(lambda request: asked.append(request), credentials=BasicAuthCredentials())

    with pytest.raises(StatusServiceError):
        await client.server_statuses()

    assert asked == []


@pytest.mark.asyncio
@pytest.mark.parametrize("answer", [
    httpx.Response(200, json={"success": False, "data": []}),
    httpx.Response(401, json={"detail": "no"}),
    httpx.Response(200, content=b"not json"),
    httpx.Response(200, json={"success": True, "data": [{"name": "no-id", "stableId": "x"}]}),
])
async def test_an_answer_that_is_not_a_success_is_an_error(answer):
    with pytest.raises(StatusServiceError):
        await client_answering(lambda request: answer).server_statuses()


def test_the_code_ships_no_status_credentials():
    from settings import Settings

    assert BasicAuthCredentials.model_validate(Settings.STATUS_SERVICE).is_set is False
