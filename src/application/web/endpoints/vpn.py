import json
from uuid import UUID
from model.account import AccessScopes
from fastapi import APIRouter, Security, Response, Path, Body, Depends, HTTPException
from pydantic.networks import IPvAnyAddress

from sdk.web.rest.response import APIResponse, RestApiInterface
from sdk.security.oauth import JWTTokenGetter
from sdk.security.model import Token
from sdk.web.dependencies import get_location_info
from sdk.geolocation import LocationInfo

from usecases.api.vpn.base import RouteRule, Routing
from usecases.api.vpn.tls_fingerprint import V4_TLS_FINGERPRINT

from usecases.api.vpn.availability.usecase import VPNAvailableServersUseCase
from usecases.api.vpn.availability.request import VPNAvailabilityRequest
from usecases.api.vpn.availability.response import VPNAvailabilityResponse

from usecases.api.vpn.get_config.usecase import VPNGetConfigUseCase
from usecases.api.vpn.get_config.request import VPNGetConfigRequest
from usecases.api.vpn.get_config.response import VPNGetConfigResponse

from usecases.api.vpn.v2.get_config.usecase import VPNGetVPNConfigV2UseCase
from usecases.api.vpn.v2.get_config.request import VPNGetConfigV2Request
from usecases.api.vpn.v2.get_config.response import VPNGetConfigV2Response

from usecases.api.vpn.v3.get_config.usecase import VPNGetVPNConfigV3UseCase
from usecases.api.vpn.v3.get_config.request import VPNGetConfigV3Request
from usecases.api.vpn.v3.get_config.response import VPNGetConfigV3Response

from usecases.api.vpn.v2.availability.usecase import VPNAvailableServersV2UseCase
from usecases.api.vpn.v2.availability.request import VPNAvailabilityV2Request
from usecases.api.vpn.v2.availability.response import VPNAvailabilityV2Response

from usecases.api.vpn.v2.routing.get import GetAvailableRoutesRequest, GetAvailableRoutesResponse, GetAvailableRoutesUseCase

from settings import Settings


router_v1 = APIRouter(prefix="/v1/vpn")
router_v2 = APIRouter(prefix="/v2/vpn")
router_v3 = APIRouter(prefix="/v3/vpn")
router_v4 = APIRouter(prefix="/v4/vpn")
get_token = JWTTokenGetter(secret=Settings.JWT_SECRET)


tags_metadata = [
    {
        "name": "VPN",
        "description": "VPN availability and configs methods",
    }
]


@router_v1.get("/availability", response_model=APIResponse[VPNAvailabilityResponse], tags=["VPN"], deprecated=True)
async def availability(
        token: Token = Security(get_token, scopes=[AccessScopes.vpn.value])
) -> Response:
    request = VPNAvailabilityRequest(token=token)
    uc = VPNAvailableServersUseCase()
    response = await uc.execute(request)
    return RestApiInterface.make_response(response)


@router_v1.get("/config/{server_id}", response_model=APIResponse[VPNGetConfigResponse], tags=["VPN"], deprecated=True)  # noqa
async def config(
        server_id: UUID = Path(..., description="Server id"),
        token: Token = Security(get_token, scopes=[AccessScopes.vpn.value])
) -> Response:
    request = VPNGetConfigRequest(
        id=server_id,
        token=token
    )
    uc = VPNGetConfigUseCase()
    response = await uc.execute(request)
    return RestApiInterface.make_response(response)


@router_v2.get("/availability", response_model=APIResponse[VPNAvailabilityV2Response], tags=["VPN"])
async def availability_v2(
        token: Token = Security(get_token, scopes=[AccessScopes.vpn.value]),
        location: LocationInfo = Depends(get_location_info)
) -> Response:
    request = VPNAvailabilityV2Request(token=token, location=location)
    uc = VPNAvailableServersV2UseCase()
    response = await uc.execute(request)
    return RestApiInterface.make_response(response)


@router_v2.post("/config", response_model=APIResponse[VPNGetConfigV3Response], tags=["VPN"], deprecated=True)
async def config_v2(
        group_id: UUID = Body(..., description="Server group id"),
        routing: Routing | None = Body(default=None, description="Routing rules requested by users"),
        dns: list[IPvAnyAddress] | None = Body(
            description="User preferred dns servers to use inside network", default_factory=list,
        ),
        token: Token = Security(get_token, scopes=[AccessScopes.vpn.value]),
        location: LocationInfo = Depends(get_location_info),
) -> Response:
    """
    DEPRECATED: Returns v3 config format. Use v3/config endpoint instead.
    """
    request = VPNGetConfigV3Request(
        group_id=group_id,
        token=token,
        dns=dns,
        routing=routing,
        location=location,
    )
    uc = VPNGetVPNConfigV3UseCase()
    response = await uc.execute(request)
    return RestApiInterface.make_response(response)


@router_v2.get("/availableRoutes", response_model=APIResponse[GetAvailableRoutesResponse], tags=["VPN"])
async def availability_v2(
        token: Token = Security(get_token, scopes=[AccessScopes.vpn.value]),
        location: LocationInfo = Depends(get_location_info)
) -> Response:
    request = GetAvailableRoutesRequest(token=token, location=location)
    uc = GetAvailableRoutesUseCase()
    response = await uc.execute(request)
    return RestApiInterface.make_response(response)


@router_v3.post("/config", response_model=APIResponse[VPNGetConfigV3Response], tags=["VPN"])
async def config_v3(
        group_id: UUID = Body(..., description="Server group id"),
        routing: Routing | None = Body(default=None, description="Routing rules requested by users"),
        dns: list[IPvAnyAddress] | None = Body(
            description="User preferred dns servers to use inside network", default_factory=list,
        ),
        token: Token = Security(get_token, scopes=[AccessScopes.vpn.value]),
        location: LocationInfo = Depends(get_location_info)
) -> Response:
    """
    Get VPN configuration in xray-core compatible format.

    Each server entry of a Trojan outbound the client dials itself (no `proxySettings`) carries
    `ip_address`, the server's IPv4 address, next to the host name in `address`; `serverName` and
    the WebSocket host stay the host name. An outbound carried through a bridge has none. Not an
    Xray key: a client may dial `ip_address` instead of resolving `address`. See docs/ROUTING.md.
    """
    request = VPNGetConfigV3Request(
        group_id=group_id,
        token=token,
        dns=dns,
        routing=routing,
        location=location,
    )
    uc = VPNGetVPNConfigV3UseCase()
    response = await uc.execute(request)
    return RestApiInterface.make_response(response)


@router_v4.post("/config", response_model=APIResponse[VPNGetConfigV3Response], tags=["VPN"])
async def config_v4(
        group_id: UUID = Body(..., description="Server group id"),
        routing: Routing | None = Body(default=None, description="Routing rules requested by users"),
        dns: list[IPvAnyAddress] | None = Body(
            description="User preferred dns servers to use inside network", default_factory=list,
        ),
        token: Token = Security(get_token, scopes=[AccessScopes.vpn.value]),
        location: LocationInfo = Depends(get_location_info)
) -> Response:
    """
    Get VPN configuration in xray-core compatible format: the configuration of v3/config, with the
    uTLS `fingerprint` V4_TLS_FINGERPRINT in the TLS settings of every Trojan outbound. For apps
    whose Xray-core takes a fingerprint. See docs/ROUTING.md, "TLS client fingerprint".
    """
    request = VPNGetConfigV3Request(
        group_id=group_id,
        token=token,
        dns=dns,
        routing=routing,
        location=location,
        tls_fingerprint=V4_TLS_FINGERPRINT,
    )
    uc = VPNGetVPNConfigV3UseCase()
    response = await uc.execute(request)
    return RestApiInterface.make_response(response)
