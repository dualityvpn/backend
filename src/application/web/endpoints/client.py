from model.account import AccessScopes

from fastapi import APIRouter, Security, Response, Query, Body, Depends
from uuid import UUID

from sdk.web.rest.response import APIResponse, RestApiInterface
from sdk.security.oauth import JWTTokenGetter
from sdk.security.model import Token
from sdk.web.dependencies import get_location_info
from sdk.geolocation import LocationInfo

from settings import Settings

from usecases.api.client.platform import Platform
from usecases.api.client.version import GetClientVersionUseCase, GetLatestClientVersionRequest, LatestVersion
from usecases.api.client.features import GetClientFeaturesRequest, GetClientFeaturesUseCase, ClientFeatures
from usecases.api.client.touch import ClientConnectionTouchRequest, ClientTouchUseCase, ClientConnectionTouchResponse
from usecases.api.client.report import ConnectionReportRequest, ConnectionReportUseCase, ConnectionReportResponse


router_v1 = APIRouter(prefix="/v1/client")
get_token = JWTTokenGetter(secret=Settings.JWT_SECRET)


tags_metadata = [
    {
        "name": "Client",
        "description": "Client Apps configs and feature toggling",
    }
]


@router_v1.get("/version", response_model=APIResponse[LatestVersion], tags=["Client"])
async def get_latest_version(
        token: Token = Security(get_token, scopes=[AccessScopes.profile_read.value]),
        platform: Platform = Query(description="Target platform")
) -> Response:
    """
    Get Latest app version
    """
    request = GetLatestClientVersionRequest(token=token, platform=platform)
    uc = GetClientVersionUseCase()
    response = await uc.execute(request)
    return RestApiInterface.make_response(response)


@router_v1.get("/features", response_model=APIResponse[ClientFeatures], tags=["Client"])
async def get_available_features(
        token: Token = Security(get_token, scopes=[AccessScopes.profile_read.value]),
        platform: Platform = Query(description="Target platform")
) -> Response:
    """
    Get app available features
    """
    request = GetClientFeaturesRequest(token=token, platform=platform)
    uc = GetClientFeaturesUseCase()
    response = await uc.execute(request)
    return RestApiInterface.make_response(response)


@router_v1.get("/connection/touch", response_model=APIResponse[ClientConnectionTouchResponse], tags=["Client"])
async def touch(
        token: Token = Security(get_token, scopes=[AccessScopes.profile_read.value]),
        platform: Platform = Query(description="Target platform"),
        location: LocationInfo = Depends(get_location_info)
) -> Response:
    """
    Touch server handle to assert connection
    """
    request = ClientConnectionTouchRequest(token=token, platform=platform, location=location)
    uc = ClientTouchUseCase()
    response = await uc.execute(request)
    return RestApiInterface.make_response(response)


@router_v1.post("/connection/report", response_model=APIResponse[ConnectionReportResponse], tags=["Client"])
async def report(
        platform: Platform = Body(description="Target platform"),
        description: str = Body(description="Any brief text description"),
        config_id: UUID = Body(description="Config / Connection id, provided by get config methods"),
        token: Token = Security(get_token, scopes=[AccessScopes.profile_read.value]),
) -> Response:
    """
    Report server / connection
    """
    request = ConnectionReportRequest(token=token, platform=platform)
    uc = ConnectionReportUseCase()
    response = await uc.execute(request)
    return RestApiInterface.make_response(response)
