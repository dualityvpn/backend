"""The public subscription URL for VPN clients (the token is the credential) and the account's own endpoints."""
from typing import Annotated

from fastapi import APIRouter, Depends, Header, Path, Query, Response, Security

from model.account import AccessScopes
from sdk.geolocation import LocationInfo
from sdk.security.model import Token
from sdk.security.oauth import JWTTokenGetter
from sdk.security.rate_limiter import (
    RateLimitExceeded,
    subscription_rate_limiter,
    subscription_token_key,
    subscription_token_rate_limiter,
)
from sdk.web.dependencies import get_location_info
from sdk.web.rest.response import APIResponse, RestApiInterface

from settings import Settings

from usecases.api.vpn.subscription.info import GetSubscriptionInfoUseCase, RotateSubscriptionUseCase
from usecases.api.vpn.subscription.models import (
    GetSubscriptionInfoRequest,
    RotateSubscriptionRequest,
    RotateSubscriptionResponse,
    ServeSubscriptionRequest,
    SubscriptionInfoResponse,
)
from usecases.api.vpn.subscription.serve import ServeSubscriptionUseCase
from usecases.api.vpn.subscription.token import SubscriptionToken


router_v1 = APIRouter(prefix="/v1/sub")
profile_router_v1 = APIRouter(prefix="/v1/profile/subscription")
get_token = JWTTokenGetter(secret=Settings.JWT_SECRET)

tags_metadata = [
    {
        "name": "Subscription",
        "description": "Per-user subscription URL for third-party VPN clients",
    }
]

# Nothing in an answer of the public endpoint may be cached or tell why it failed.
NO_STORE = {"cache-control": "no-store"}


@router_v1.get("/{token}", tags=["Subscription"])
async def subscription(
        token: str = Path(description="The account's subscription token"),
        format: str | None = Query(default=None, description="json (full xray configs) or links (trojan:// list)"),
        bridge: bool | None = Query(default=None, description="Force the bridge chain on or off (xray JSON only)"),
        user_agent: Annotated[str | None, Header()] = None,
        location: LocationInfo = Depends(get_location_info),
        _: None = Depends(subscription_rate_limiter),
) -> Response:
    """
    The subscription a VPN client imports and refreshes.

    By default a base64 list of trojan:// links. Xray-core clients known to take
    them (Happ, v2rayNG, v2rayN, Streisand), and anyone asking with
    `?format=json`, get a JSON array of full xray configs instead: the same
    config `POST /v3/vpn/config` builds, with routing and the bridge chain.

    Limited per client address (always, whatever RATE_LIMIT_ENABLED says), and
    per subscription once the token is known to be a real one.
    """
    user = await SubscriptionToken.find_user(token)
    if user is None:
        return Response(status_code=404, content="", headers=NO_STORE)
    try:
        await subscription_token_rate_limiter.hit(subscription_token_key(token))
    except RateLimitExceeded as limited:
        return Response(status_code=429, content="", headers={**NO_STORE, **limited.headers})
    request = ServeSubscriptionRequest(
        user=user,
        requested_format=format,
        user_agent=user_agent,
        location=location,
        bridge=bridge,
    )
    response = await ServeSubscriptionUseCase().execute(request)
    if response.has_errors():
        # Nothing about the failure goes back to the caller.
        return Response(status_code=503, content="", headers=NO_STORE)
    content = response.value
    return Response(status_code=200, content=content.body, media_type=content.media_type, headers=content.headers)


@profile_router_v1.get("", response_model=APIResponse[SubscriptionInfoResponse], tags=["Subscription"])
async def subscription_info(
        token: Token = Security(get_token, scopes=[AccessScopes.profile_read.value])
) -> Response:
    """
    The account's plan, expiry, traffic usage and subscription URL.
    """
    request = GetSubscriptionInfoRequest(token=token)
    uc = GetSubscriptionInfoUseCase()
    response = await uc.execute(request)
    return RestApiInterface.make_response(response)


@profile_router_v1.post("/rotate", response_model=APIResponse[RotateSubscriptionResponse], tags=["Subscription"])
async def rotate_subscription(
        token: Token = Security(get_token, scopes=[AccessScopes.profile_write.value])
) -> Response:
    """
    Replace the subscription URL and revoke the VPN credentials handed out so far.
    """
    request = RotateSubscriptionRequest(token=token)
    uc = RotateSubscriptionUseCase()
    response = await uc.execute(request)
    return RestApiInterface.make_response(response)
