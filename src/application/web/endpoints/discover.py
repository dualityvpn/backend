from uuid import UUID
import base64

from model.vpn.protocols import VPNProtocol
from fastapi import APIRouter, Response, Body, Query

from sdk.usecase import ApplicationError
from sdk.web.rest.response import APIResponse, RestApiInterface
from sdk.security.oauth import JWTTokenGetter

from usecases.api.internal.discover.request import (
    DiscoverVPNDualityXrayRequest,
    DiscoverVPNServerRequest,
    DiscoverVPNOutlineRequest,
)
from usecases.api.internal.discover.usecase import DiscoverVPNServerUseCase
from usecases.api.internal.discover.response import DiscoverVPNServerResponse

from usecases.api.internal.destroy.request import DestroyVPNServerRequest
from usecases.api.internal.destroy.response import DestroyVPNServerResponse
from usecases.api.internal.destroy.usecase import DestroyVPNServerUseCase

from usecases.api.internal.subscribe.request import SubscribeDualityNodesListRequest
from usecases.api.internal.subscribe.response import SubscribeDualityNodesListResponse
from usecases.api.internal.subscribe.usecase import SubscribeDualityNodesListUseCase


from settings import Settings


router_v1 = APIRouter(prefix="/v1/system/discover")
get_token = JWTTokenGetter(secret=Settings.JWT_SECRET)


tags_metadata = [
    {
        "name": "VPN Discovery API",
        "description": "Server Discovery",
    }
]


@router_v1.post("/outline", response_model=APIResponse[DiscoverVPNServerResponse], tags=["VPN Discovery API"])
async def discover_outline(
        api_key: str = Body(description="Outline server management key"),
        api_page: str = Body(description="REST API postfix for managing outline server"),
        api_port: int = Body(description="RESP API port"),

        host_name: str = Body(description="Server name assigned during deployment"),
        address: str = Body(description="Server IP address"),
        keys_port: int = Body(description="User access port"),

        access_key: str = Body(description="Guess me"),
) -> Response:
    """
    Outline server deployment discovery endpoint
    """
    request = DiscoverVPNServerRequest(
        access_key=access_key,
        protocol=VPNProtocol.outline,
        discovery_request=DiscoverVPNOutlineRequest(
            api_key=api_key,
            api_port=api_port,
            api_page=api_page,

            host_name=host_name,
            address=address,
            keys_port=keys_port,
        )
    )
    uc = DiscoverVPNServerUseCase()
    response = await uc.execute(request)
    return RestApiInterface.make_response(response)


@router_v1.post("/xrayduality", response_model=APIResponse[DiscoverVPNServerResponse], tags=["VPN Discovery API"])
async def discover_xray_duality(
        server: dict = Body(description="Server config"),
        access_key: str = Body(description="Guess me"),
) -> Response:
    """
    VPN-node duality (based on xray) discovery endpoint
    """
    request = DiscoverVPNServerRequest(
        access_key=access_key,
        protocol=VPNProtocol.xray_duality,
        discovery_request=DiscoverVPNDualityXrayRequest.model_validate(server),
    )
    uc = DiscoverVPNServerUseCase()
    response = await uc.execute(request)
    return RestApiInterface.make_response(response)


@router_v1.post("/xrayduality/destroy", response_model=APIResponse[DestroyVPNServerResponse], tags=["VPN Discovery API"])
async def discover_xray_duality(
        server_uuid: UUID = Body(description="Server config"),
        access_key: str = Body(description="Guess me")
) -> Response:
    """
    Terraform destroy hook
    """
    request = DestroyVPNServerRequest(
        access_key=access_key,
        protocol=VPNProtocol.xray_duality,
        server_uuid=server_uuid,
    )
    uc = DestroyVPNServerUseCase()
    response = await uc.execute(request)
    return RestApiInterface.make_response(response)


@router_v1.get("/xrayduality/subscribe", response_model=APIResponse[SubscribeDualityNodesListResponse], tags=["VPN Discovery API"])
async def monitoring_subscription(
        access_key: str = Query(description="Guess me")
) -> Response:
    """
    Subscription monitoring for xray-checker
    """
    request = SubscribeDualityNodesListRequest(access_key=access_key)
    uc = SubscribeDualityNodesListUseCase()
    try:
        response = await uc.execute(request)
        response.raise_for_first_error()
    except ApplicationError as e:
        return Response(status_code=e.status or 500, content=e.message)
    data: str = "\n".join(response.value.links)
    payload: bytes = base64.b64encode(data.encode("utf-8"))
    return Response(status_code=200, content=payload)
