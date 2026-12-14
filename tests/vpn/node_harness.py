"""A real node on this machine: Xray with the node's statistics settings and the node gateway.

For tests of what the backend and a node agree on. Needs two programs and is skipped without
them: ``xray`` on the PATH, and the gateway of the node repository, built with
``go build -o <path> ./cmd/gateway`` and named in ``VPN_NODE_GATEWAY`` (or ``vpn-node-gateway``
on the PATH).

The node here differs from a deployed one in transport only: the Trojan inbound takes plain TCP
instead of WebSocket behind nginx, and the gateway listens on a local TCP port. Clients, counters
and the gateway's API are the real ones.
"""
import hashlib
import os
import shutil
import socket
import socketserver
import subprocess
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from uuid import UUID

import httpx
from pydantic import BaseModel, Field

from sdk.xtls.models import (
    ApiObject,
    InboundObject,
    LogObject,
    OutboundObject,
    PolicyObject,
    RoutingObject,
    RoutingRuleObject,
    StatsObject,
    XTLSConfig,
)
from sdk.xtls.models.base import LogLevel, ProtocolType
from sdk.xtls.models.policy import PolicyLevelObject, SystemPolicyObject

XRAY = shutil.which("xray")
GATEWAY = os.environ.get("VPN_NODE_GATEWAY") or shutil.which("vpn-node-gateway")
MISSING = "needs the xray binary and the node gateway (VPN_NODE_GATEWAY), see tests/vpn/node_harness.py"

LOCALHOST = "127.0.0.1"
INBOUND_TAG = "inbound"  # the tag the backend names when it adds a client
API_TAG = "api"
START_TIMEOUT = 15.0


def free_port() -> int:
    with socket.socket() as probe:
        probe.bind((LOCALHOST, 0))
        return probe.getsockname()[1]


def wait_for_port(port: int, what: str) -> None:
    deadline = time.monotonic() + START_TIMEOUT
    while time.monotonic() < deadline:
        with socket.socket() as probe:
            probe.settimeout(0.2)
            if probe.connect_ex((LOCALHOST, port)) == 0:
                return
        time.sleep(0.05)
    raise RuntimeError(f"{what} did not start listening on {port}")


class _Echo(socketserver.BaseRequestHandler):
    """Answers every chunk with the same bytes: what a client sends is also what it gets back."""

    def handle(self) -> None:
        while chunk := self.request.recv(65536):
            self.request.sendall(chunk)


class _EchoServer(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True


class NginxLike(httpx.AsyncBaseTransport):
    """What nginx does in front of a node's gateway: the backend's
    ``https://<node>/<api path>/api/...`` reaches the gateway as ``/api/...``."""

    def __init__(self, gateway_port: int, api_path: str) -> None:
        self._gateway = httpx.AsyncHTTPTransport()
        self._gateway_port = gateway_port
        self._prefix = f"/{api_path}"

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        path = request.url.raw_path.decode()
        if not path.startswith(self._prefix):
            return httpx.Response(404, request=request)
        forwarded = httpx.Request(
            request.method,
            f"http://{LOCALHOST}:{self._gateway_port}{path[len(self._prefix):]}",
            headers=[(k, v) for k, v in request.headers.raw if k.lower() != b"host"],
            content=await request.aread(),
        )
        return await self._gateway.handle_async_request(forwarded)

    async def aclose(self) -> None:
        await self._gateway.aclose()


@dataclass
class LocalNode:
    """A running node. ``send`` is a client's traffic through the tunnel."""

    inbound_port: int
    gateway_port: int
    echo_port: int
    processes: list[subprocess.Popen]
    echo: _EchoServer

    def client(self, api_path: str) -> httpx.AsyncClient:
        """An HTTP client that reaches this node's gateway the way the backend reaches a node."""
        return httpx.AsyncClient(transport=NginxLike(self.gateway_port, api_path), timeout=10)

    def send(self, password: str, size: int) -> int:
        """Send ``size`` bytes through the tunnel as the client with ``password``; the echo
        returns them. Gives the number of bytes that came back (0 when the node refused)."""
        header = (
            hashlib.sha224(password.encode()).hexdigest().encode() + b"\r\n"
            + b"\x01"                                                     # connect
            + b"\x01" + socket.inet_aton(LOCALHOST) + self.echo_port.to_bytes(2, "big")
            + b"\r\n"
        )
        received = 0
        with socket.create_connection((LOCALHOST, self.inbound_port), timeout=5) as tunnel:
            tunnel.settimeout(2)
            tunnel.sendall(header + b"x" * size)
            try:
                while received < size:
                    chunk = tunnel.recv(65536)
                    if not chunk:
                        break
                    received += len(chunk)
            except TimeoutError:
                pass
        return received

    def stop(self) -> None:
        for process in self.processes:
            process.terminate()
        for process in self.processes:
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
        self.echo.shutdown()
        self.echo.server_close()


def node_config(inbound_port: int, api_port: int) -> XTLSConfig:
    """The statistics, policy and API settings of a deployed node; the inbound on plain TCP."""
    return XTLSConfig(
        log=LogObject(loglevel=LogLevel.WARNING, access="none"),
        api=ApiObject(tag=API_TAG, services=["HandlerService", "StatsService"]),
        stats=StatsObject(),
        policy=PolicyObject(
            levels={"0": PolicyLevelObject(stats_user_uplink=True, stats_user_downlink=True)},
            system=SystemPolicyObject(stats_inbound_uplink=True, stats_inbound_downlink=True),
        ),
        inbounds=[
            InboundObject(tag=INBOUND_TAG, listen=LOCALHOST, port=inbound_port, protocol=ProtocolType.TROJAN,
                          settings=TrojanInboundSettings().model_dump()),
            InboundObject(tag=API_TAG, listen=LOCALHOST, port=api_port, protocol=ProtocolType.DOKODEMO_DOOR,
                          settings=DokodemoSettings(address=LOCALHOST).model_dump()),
        ],
        outbounds=[OutboundObject(protocol=ProtocolType.FREEDOM, tag="direct")],
        routing=RoutingObject(rules=[RoutingRuleObject(type="field", inbound_tag=[API_TAG], outbound_tag=API_TAG)]),
    )


class TrojanInboundSettings(BaseModel):
    """Settings of the Trojan inbound: the clients are added through the gateway."""

    clients: list[dict[str, str]] = Field(default_factory=list)


class DokodemoSettings(BaseModel):
    """Settings of the inbound Xray's API listens on."""

    address: str


class GatewayConfig(BaseModel):
    """The node gateway's configuration file (``internal/config`` of the node repository)."""

    class Server(BaseModel):
        address: str
        port: str

    class GRPC(BaseModel):
        user_service_address: str

    class Xray(BaseModel):
        config_path: str

    class Restart(BaseModel):
        trigger_path: str

    server: Server
    grpc: GRPC
    xray: Xray
    restart: Restart

    def to_yaml(self) -> str:
        """The file's text. JSON is valid YAML, so the model's own JSON is written as it is."""
        return self.model_dump_json(indent=2)


def start_node(folder: Path) -> LocalNode:
    inbound_port, api_port, gateway_port = free_port(), free_port(), free_port()

    echo = _EchoServer((LOCALHOST, 0), _Echo)
    threading.Thread(target=echo.serve_forever, daemon=True).start()

    xray_file = folder / "xray.json"
    xray_file.write_text(node_config(inbound_port, api_port).to_json())
    gateway_file = folder / "gateway.yaml"
    gateway_file.write_text(GatewayConfig(
        server=GatewayConfig.Server(address=LOCALHOST, port=str(gateway_port)),
        grpc=GatewayConfig.GRPC(user_service_address=f"{LOCALHOST}:{api_port}"),
        xray=GatewayConfig.Xray(config_path=str(xray_file)),
        restart=GatewayConfig.Restart(trigger_path=str(folder / "restart")),
    ).to_yaml())

    processes: list[subprocess.Popen] = []
    try:
        with open(folder / "xray.log", "w") as log:
            processes.append(subprocess.Popen([XRAY, "run", "-c", str(xray_file)], stdout=log, stderr=log))
        wait_for_port(api_port, "xray")
        with open(folder / "gateway.log", "w") as log:
            processes.append(subprocess.Popen([GATEWAY, "-config", str(gateway_file)], stdout=log, stderr=log))
        wait_for_port(gateway_port, "the gateway")
    except Exception:
        for process in processes:
            process.kill()
        echo.shutdown()
        raise
    return LocalNode(inbound_port, gateway_port, echo.server_address[1], processes, echo)


def client_name(user_id: UUID) -> str:
    """How the backend names an account's client on a node."""
    return str(user_id)
