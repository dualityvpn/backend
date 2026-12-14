"""Traffic counters between the backend and a real node (Xray and the node gateway on this machine).

What is exercised end to end: the adapter adds clients through the gateway, the clients send
bytes through the Trojan inbound, and the adapter reads and resets counters the way the traffic
monitor and the admin reset do. Skipped where the two programs are absent (CI).
"""
from collections.abc import AsyncIterator, Iterator
from pathlib import Path
from unittest.mock import patch
from uuid import UUID, uuid4

import httpx
import pytest
import pytest_asyncio

from adapters.vpn_server import xrayduality
from model.vpn.usage import NetworkUsage
from tests.telegram.telegram_fakes import make_server
from tests.vpn import node_harness
from tests.vpn.node_harness import LocalNode

pytestmark = pytest.mark.skipif(not (node_harness.XRAY and node_harness.GATEWAY), reason=node_harness.MISSING)

KILOBYTE = 1024


@pytest.fixture
def node(tmp_path: Path) -> Iterator[LocalNode]:
    running = node_harness.start_node(tmp_path)
    yield running
    running.stop()


@pytest_asyncio.fixture
async def adapter(node: LocalNode) -> AsyncIterator[xrayduality.VPNXRAYDualityAdapter]:
    server = make_server(True)
    client = node.client(server.server.api_path)
    with patch.object(xrayduality, "_get_shared_client", return_value=client):
        yield xrayduality.VPNXRAYDualityAdapter(server=server)
    await client.aclose()


class Account:
    """An account with access to the node: its id is the client's name there."""

    def __init__(self) -> None:
        self.id: UUID = uuid4()
        self.password: str = uuid4().hex


async def with_access(adapter: xrayduality.VPNXRAYDualityAdapter, count: int) -> list[Account]:
    accounts = [Account() for _ in range(count)]
    for account in accounts:
        assert await adapter._issue_access_request(account.id, account.password) is True
    return accounts


async def used(adapter: xrayduality.VPNXRAYDualityAdapter) -> NetworkUsage:
    """The node's counters as they stand, without resetting them."""
    return await adapter.get_traffic_stats(reset=False)


def total(usage: NetworkUsage, account: Account) -> int:
    counters = usage.users.get(account.id)
    return counters.total if counters else 0


def by_account(usage: NetworkUsage) -> dict[UUID, tuple[int, int]]:
    """Every account's counters. The inbound's own total is left out: it also counts the
    gateway's calls to Xray, so it moves between two reads."""
    return {account: (counters.uplink, counters.downlink) for account, counters in usage.users.items()}


@pytest.mark.asyncio
async def test_traffic_is_counted_per_account(node, adapter):
    first, second = await with_access(adapter, 2)

    assert node.send(first.password, 4 * KILOBYTE) == 4 * KILOBYTE
    assert node.send(second.password, 16 * KILOBYTE) == 16 * KILOBYTE
    usage = await used(adapter)

    # Each byte goes up and comes back, plus the request header on the way up.
    assert 8 * KILOBYTE <= total(usage, first) < 9 * KILOBYTE
    assert 32 * KILOBYTE <= total(usage, second) < 33 * KILOBYTE
    assert usage.inbound.total >= total(usage, first) + total(usage, second)


@pytest.mark.asyncio
async def test_resetting_one_account_leaves_the_others_counters(node, adapter):
    reset, other, third = await with_access(adapter, 3)
    for account in (reset, other, third):
        node.send(account.password, 8 * KILOBYTE)
    before = await used(adapter)

    assert await adapter._reset_traffic(reset.id) is True
    after = await used(adapter)

    assert total(after, reset) == 0
    assert total(after, other) == total(before, other) > 0
    assert total(after, third) == total(before, third) > 0


@pytest.mark.asyncio
async def test_a_reset_does_not_touch_the_inbounds_own_counters(node, adapter):
    (account,) = await with_access(adapter, 1)
    node.send(account.password, 8 * KILOBYTE)
    before = await used(adapter)

    await adapter._reset_traffic(account.id)

    assert (await used(adapter)).inbound.total >= before.inbound.total > 0


@pytest.mark.asyncio
async def test_an_account_is_counted_from_zero_after_its_reset(node, adapter):
    (account,) = await with_access(adapter, 1)
    node.send(account.password, 8 * KILOBYTE)
    await adapter._reset_traffic(account.id)

    node.send(account.password, 2 * KILOBYTE)

    assert 4 * KILOBYTE <= total(await used(adapter), account) < 5 * KILOBYTE


@pytest.mark.asyncio
async def test_a_second_reset_changes_nothing(node, adapter):
    reset, other = await with_access(adapter, 2)
    for account in (reset, other):
        node.send(account.password, 4 * KILOBYTE)
    await adapter._reset_traffic(reset.id)
    before = await used(adapter)

    assert await adapter._reset_traffic(reset.id) is True

    assert by_account(await used(adapter)) == by_account(before)


@pytest.mark.asyncio
async def test_resetting_an_account_that_sent_nothing_changes_nothing(node, adapter):
    idle, busy = await with_access(adapter, 2)
    node.send(busy.password, 4 * KILOBYTE)
    before = await used(adapter)

    assert await adapter._reset_traffic(idle.id) is True

    assert by_account(await used(adapter)) == by_account(before)


@pytest.mark.asyncio
async def test_resetting_an_account_the_node_never_had_changes_nothing(node, adapter):
    (busy,) = await with_access(adapter, 1)
    node.send(busy.password, 4 * KILOBYTE)
    before = await used(adapter)

    assert await adapter._reset_traffic(uuid4()) is True

    assert by_account(await used(adapter)) == by_account(before)


@pytest.mark.asyncio
async def test_the_reset_through_an_access_record_is_the_same_reset(node, adapter):
    reset, other = await with_access(adapter, 2)
    for account in (reset, other):
        node.send(account.password, 4 * KILOBYTE)
    before = await used(adapter)
    access = await adapter.issue_pooled_access()
    access.server.settings.user_id = reset.id

    assert await adapter.reset_traffic(access) is True
    after = await used(adapter)

    assert total(after, reset) == 0
    assert total(after, other) == total(before, other) > 0


@pytest.mark.asyncio
async def test_the_monitors_poll_reads_everything_once(node, adapter):
    first, second = await with_access(adapter, 2)
    for account in (first, second):
        node.send(account.password, 4 * KILOBYTE)

    polled = await adapter.get_traffic_stats(reset=True)
    again = await adapter.get_traffic_stats(reset=True)

    assert total(polled, first) > 0 and total(polled, second) > 0
    assert total(again, first) == 0 and total(again, second) == 0


@pytest.mark.asyncio
async def test_a_client_that_is_not_an_accounts_does_not_cost_the_node_its_report(node, adapter):
    (account,) = await with_access(adapter, 1)
    stranger_password = uuid4().hex
    async with node.client("probe") as gateway:
        added = await gateway.post("https://node.test/probe/api/v1/users/", json={
            "email": f"probe-{uuid4().hex[:8]}", "inboundTag": "inbound", "password": stranger_password,
        })
    assert added.status_code == httpx.codes.CREATED, added.text
    node.send(account.password, 4 * KILOBYTE)
    assert node.send(stranger_password, 4 * KILOBYTE) == 4 * KILOBYTE

    usage = await used(adapter)

    assert list(usage.users) == [account.id]
    assert total(usage, account) > 0


@pytest.mark.asyncio
async def test_a_client_removed_from_the_node_is_refused(node, adapter):
    (account,) = await with_access(adapter, 1)
    assert node.send(account.password, KILOBYTE) == KILOBYTE

    assert await adapter._revoke_access_request(account.id) is True

    assert node.send(account.password, KILOBYTE) == 0
