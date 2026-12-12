from datetime import date
from uuid import UUID
from typing import Any
import secrets
from fastapi.security import HTTPBasic, HTTPBasicCredentials
from fastapi import APIRouter, Response, Path, Body, Depends, HTTPException, Query, status, Request

from sdk.web.rest.response import APIResponse, RestApiInterface
from sdk.security.oauth import JWTTokenGetter
from sdk.security.rate_limiter import admin_rate_limiter, admin_auth_rate_limiter

from settings import Settings
from application.setup.secrets import is_set
from usecases.api.admin.servers.list_servers import ListServersRequest, ListServersResponse, ListServersUseCase
from usecases.api.admin.servers.enable import EnableServerRequest, EnableServerResponse, EnableServerUseCase
from usecases.api.admin.servers.disable import DisableServerResponse, DisableServerRequest, DisableServerUseCase
from usecases.api.admin.servers.get import GetServerInfoRequest, GetServerInfoResponse, GetServerInfoUseCase

from usecases.api.admin.regions.list_regions import ListRegionsRequest, ListRegionsResponse, ListRegionsUseCase
from usecases.api.admin.regions.enable import EnableRegionRequest, EnableRegionResponse, EnableRegionUseCase
from usecases.api.admin.regions.disable import DisableRegionRequest, DisableRegionResponse, DisableRegionUseCase
from usecases.api.admin.regions.create import CreateRegionRequest, CreateRegionResponse, CreateRegionUseCase
from usecases.api.admin.regions.server_add import (
    AddServerToRegionRequest, AddServerToRegionResponse, AddServerToRegionUseCase
)
from usecases.api.admin.regions.server_remove import (
    RemoveServerFromRegionRequest, RemoveServerFromRegionResponse, RemoveServerFromRegionUseCase
)

from usecases.api.admin.users.ban import BanUserRequest, BanUserResponse, BanUserUseCase, BanReason
from usecases.api.admin.users.unban import UnbanUserRequest, UnbanUserResponse, UnbanUserUseCase
from usecases.api.admin.users.restore import RestoreUserRequest, RestoreUserResponse, RestoreUserUseCase
from usecases.api.admin.users.get_traffic import GetUserStatsRequest, GetUserStatsResponse, GetUserStatsUseCase
from usecases.api.admin.users.reset_usage import (
    ResetUserTrafficUsageRequest,
    ResetUserTrafficUsageUseCase,
    ResetUserTrafficUsageResponse
)

from usecases.api.admin.users.add_traffic import (
    AddTrafficUserRequest,
    AddTrafficUserUseCase,
    AddTrafficUserResponse
)

from usecases.api.admin.users.plan import (
    GrantUserPlanRequest,
    GrantUserPlanUseCase,
    RevokeUserPlanRequest,
    RevokeUserPlanUseCase,
    UserPlanResponse,
)
from usecases.api.admin.users.remove_limit import (
    RemoveUserLimitsRequest,
    RemoveUserLimitsResponse,
    RemoveUserLimitsUseCase,
)

from usecases.api.admin.referrals.create_promo_code import (
    CreatePromoCodeRequest,
    CreatePromoCodeResponse,
    CreatePromoCodeUseCase
)
from usecases.api.admin.vouchers.create_batch import CreateVoucherBatchUseCase
from usecases.api.admin.vouchers.list_batches import ListVoucherBatchesUseCase
from usecases.api.admin.vouchers.partner import GiveVoucherBatchToPartnerUseCase, TakeVoucherBatchFromPartnerUseCase
from usecases.api.admin.vouchers.revoke import RevokeVoucherBatchUseCase, RevokeVoucherKeyUseCase
from usecases.api.voucher.models import (
    CreateVoucherBatchRequest,
    CreateVoucherBatchResponse,
    GiveVoucherBatchToPartnerRequest,
    ListVoucherBatchesRequest,
    ListVoucherBatchesResponse,
    RevokeVoucherBatchRequest,
    RevokeVoucherKeyRequest,
    RevokeVoucherKeyResponse,
    TakeVoucherBatchFromPartnerRequest,
    VoucherBatchSummary,
)
from usecases.api.admin.partners.stats import PartnerStatsUseCase
from usecases.api.partner.models import PartnerStatsRequest, PartnerStatsResponse
from usecases.api.vpn.pool import GetPoolStatusUseCase, PoolStatusResponse
from usecases.api.telegram_bot.models import (
    ConfigureTelegramBotRequest,
    GetTelegramBotStatusRequest,
    TelegramBotStatusResponse,
)
from usecases.api.telegram_bot.setup import ConfigureTelegramBotUseCase, GetTelegramBotStatusUseCase
from usecases.api.subscription.telegram_stars.void import (
    VoidStarsPaymentRequest,
    VoidStarsPaymentResponse,
    VoidStarsPaymentUseCase,
)


router_v1 = APIRouter(prefix="/v1/admin")
get_token = JWTTokenGetter(secret=Settings.JWT_SECRET)
security = HTTPBasic()


async def basic_auth(
    request: Request,
    credentials: HTTPBasicCredentials = Depends(security)
):
    # Apply rate limiting to authentication attempts
    await admin_auth_rate_limiter(request)

    # Unset credentials match nothing: an empty user and password must never open the admin API.
    configured = is_set(Settings.MANAGEMENT_USER) and is_set(Settings.MANAGEMENT_PASSWORD)
    correct_username = secrets.compare_digest(credentials.username, Settings.MANAGEMENT_USER)
    correct_password = secrets.compare_digest(credentials.password, Settings.MANAGEMENT_PASSWORD)

    if not (configured and correct_username and correct_password):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid username or password",
            headers={"WWW-Authenticate": "Basic"},
        )
    return credentials.username


tags_metadata = [
    {
        "name": "Admin",
        "description": "Service management",
    }
]


@router_v1.get("/server/list", response_model=APIResponse[ListServersResponse], tags=["Admin", "Server"])
async def list_servers(
        _: Any = Depends(basic_auth)
) -> Response:
    """
    List all discovered servers
    """
    request = ListServersRequest()
    response = await ListServersUseCase().execute(request)
    return RestApiInterface.make_response(response)


@router_v1.get("/server/{server_id}", response_model=APIResponse[GetServerInfoResponse], tags=["Admin", "Server"])
async def get_server(
    server_id: UUID = Path(..., description="Server id"),
    _: Any = Depends(basic_auth)
) -> Response:
    """
    Get single server info
    """
    request = GetServerInfoRequest(server_id=server_id)
    response = await GetServerInfoUseCase().execute(request)
    return RestApiInterface.make_response(response)


@router_v1.post("/server/{server_id}/enable", response_model=APIResponse[EnableServerResponse], tags=["Admin", "Server"])
async def enable_server(
    server_id: UUID = Path(..., description="Server id"),
    _: Any = Depends(basic_auth)
) -> Response:
    """
    Enable server for availability requests
    """
    request = EnableServerRequest(server_id=server_id)
    response = await EnableServerUseCase().execute(request)
    return RestApiInterface.make_response(response)


@router_v1.post("/server/{server_id}/disable", response_model=APIResponse[DisableServerResponse], tags=["Admin", "Server"])
async def disable_server(
    server_id: UUID = Path(..., description="Server id"),
    _: Any = Depends(basic_auth)
) -> Response:
    """
    Disable server for availability requests
    """
    request = DisableServerRequest(server_id=server_id)
    response = await DisableServerUseCase().execute(request)
    return RestApiInterface.make_response(response)


@router_v1.get("/region/list", response_model=APIResponse[ListRegionsResponse], tags=["Admin", "Region"])
async def list_regions(_: Any = Depends(basic_auth)) -> Response:
    """
    List all available regions
    """
    request = ListRegionsRequest()
    response = await ListRegionsUseCase().execute(request)
    return RestApiInterface.make_response(response)


@router_v1.post("/region", response_model=APIResponse[CreateRegionResponse], tags=["Admin", "Region"])
async def create_region(
    country_code: str = Body(description="Two-letter ISO 3166-1 country code, e.g. DE"),
    is_premium: bool = Body(default=False, description="Only users with a paid plan see the region"),
    _: Any = Depends(basic_auth),
    __: None = Depends(admin_rate_limiter)
) -> Response:
    """
    Create a region. A server registers only for a country that has one.
    """
    try:
        request = CreateRegionRequest(country_code=country_code, is_premium=is_premium)
    except ValueError as error:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(error)) from error
    response = await CreateRegionUseCase().execute(request)
    return RestApiInterface.make_response(response)


@router_v1.post("/region/{region_id}/enable", response_model=APIResponse[EnableRegionResponse], tags=["Admin", "Region"])
async def enable_region(
    region_id: UUID = Path(..., description="Region ID"),
    _: Any = Depends(basic_auth)
) -> Response:
    """
    Enable region for availability
    """
    request = EnableRegionRequest(region_id=region_id)
    response = await EnableRegionUseCase().execute(request)
    return RestApiInterface.make_response(response)


@router_v1.post("/region/{region_id}/disable", response_model=APIResponse[DisableRegionResponse], tags=["Admin", "Region"])
async def disable_region(
    region_id: UUID = Path(..., description="Region ID"),
    _: Any = Depends(basic_auth)
) -> Response:
    """
    Disable region for availability
    """
    request = DisableRegionRequest(region_id=region_id)
    response = await DisableRegionUseCase().execute(request)
    return RestApiInterface.make_response(response)


@router_v1.post("/region/{region_id}/add/{server_id}", response_model=APIResponse[AddServerToRegionResponse], tags=["Admin", "Region"])  # noqa
async def region_add_server(
    region_id: UUID = Path(..., description="Region ID"),
    server_id: UUID = Path(..., description="Server ID"),
    _: Any = Depends(basic_auth)
) -> Response:
    """
    Add server to region
    """
    request = AddServerToRegionRequest(region_id=region_id, server_id=server_id)
    response = await AddServerToRegionUseCase().execute(request)
    return RestApiInterface.make_response(response)


@router_v1.post("/region/{region_id}/remove/{server_id}", response_model=APIResponse[RemoveServerFromRegionResponse], tags=["Admin", "Region", "Server"])   # noqa
async def region_remove_server(
    region_id: UUID = Path(..., description="Region ID"),
    server_id: UUID = Path(..., description="Server ID"),
    _: Any = Depends(basic_auth)
) -> Response:
    """
    Remove server from region
    """
    request = RemoveServerFromRegionRequest(region_id=region_id, server_id=server_id)
    response = await RemoveServerFromRegionUseCase().execute(request)
    return RestApiInterface.make_response(response)


@router_v1.post("/region/{region_id}/remove/{server_id}", response_model=APIResponse[RemoveServerFromRegionResponse], tags=["Admin", "Region", "Server"])   # noqa
async def region_remove_server(
    region_id: UUID = Path(..., description="Region ID"),
    server_id: UUID = Path(..., description="Server ID"),
    _: Any = Depends(basic_auth)
) -> Response:
    """
    Remove server from region
    """
    request = RemoveServerFromRegionRequest(region_id=region_id, server_id=server_id)
    response = await RemoveServerFromRegionUseCase().execute(request)
    return RestApiInterface.make_response(response)


@router_v1.post("/user/{user_id}/ban", response_model=APIResponse[BanUserResponse], tags=["Admin", "User"])
async def ban_user(
    user_id: UUID = Path(..., description="User ID"),
    _: Any = Depends(basic_auth),
    __: None = Depends(admin_rate_limiter)
) -> Response:
    """
    Ban (Suspend) User from using the VPN nodes
    prevents requesting new configs
    revokes existing acess
    """
    request = BanUserRequest(user_id=user_id, reason=BanReason.ADMIN_BAN)
    response = await BanUserUseCase().execute(request)
    return RestApiInterface.make_response(response)


@router_v1.post("/user/{user_id}/unban", response_model=APIResponse[UnbanUserResponse], tags=["Admin", "User"])
async def unban_user(
    user_id: UUID = Path(..., description="User ID"),
    _: Any = Depends(basic_auth),
    __: None = Depends(admin_rate_limiter)
) -> Response:
    """
    Unban (resume) allow user connect
    """
    request = UnbanUserRequest(user_id=user_id)
    response = await UnbanUserUseCase().execute(request)
    return RestApiInterface.make_response(response)


@router_v1.post("/user/{user_id}/restore", response_model=APIResponse[RestoreUserResponse], tags=["Admin", "User"])
async def restore_user(
    user_id: UUID = Path(..., description="User ID"),
    _: Any = Depends(basic_auth),
    __: None = Depends(admin_rate_limiter)
) -> Response:
    """
    Restore a deleted (deactivated) account
    refused while another active account uses its email
    """
    request = RestoreUserRequest(user_id=user_id)
    response = await RestoreUserUseCase().execute(request)
    return RestApiInterface.make_response(response)


@router_v1.get("/user/{user_id}/traffic", response_model=APIResponse[GetUserStatsResponse], tags=["Admin", "User"])
async def get_stats(
    user_id: UUID = Path(..., description="User ID"),
    _: Any = Depends(basic_auth)
) -> Response:
    """
    Get user bandwidth stats
    """
    request = GetUserStatsRequest(user_id=user_id)
    response = await GetUserStatsUseCase().execute(request)
    return RestApiInterface.make_response(response)


@router_v1.get("/user/{user_id}/info", tags=["Admin", "User"])
async def get_user_info(
    user_id: UUID = Path(..., description="User ID"),
    _: Any = Depends(basic_auth)
) -> Response:
    """
    Get full user info including payment tier and traffic
    """
    from interfaces import UserTrafficInterface
    interface = UserTrafficInterface(user_id=user_id)
    info_json = await interface.info()
    import json
    return Response(content=info_json, media_type="application/json")


@router_v1.get("/user/by-email/{email}", tags=["Admin", "User"])
async def get_user_by_email(
    email: str = Path(..., description="User email"),
    _: Any = Depends(basic_auth)
) -> Response:
    """
    Resolve a user by email to their uuid and subscription tier.
    Used by the support automation to map an inbound email to an account.
    """
    import json
    from usecases.api.auth.base import BaseAuthUseCase
    user = await BaseAuthUseCase.find_user_by_email(email)
    if user is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="user not found")
    return Response(
        content=json.dumps({
            "uuid": str(user.uuid),
            "email": user.email,
            "tier": user.tier.tier.value if user.tier else None,
            "is_premium": user.tier.is_premium if user.tier else False,
        }),
        media_type="application/json",
    )


@router_v1.delete("/user/{user_id}/traffic", response_model=APIResponse[ResetUserTrafficUsageResponse], tags=["Admin", "User"])
async def reset_usage(
    user_id: UUID = Path(..., description="User ID"),
    _: Any = Depends(basic_auth)
) -> Response:
    """
    Resets user traffic usage
    """
    request = ResetUserTrafficUsageRequest(user_id=user_id)
    response = await ResetUserTrafficUsageUseCase().execute(request)
    return RestApiInterface.make_response(response)


@router_v1.post("/user/{user_id}/limit", response_model=APIResponse[AddTrafficUserResponse], tags=["Admin", "User"])
async def add_traffic(
    user_id: UUID = Path(..., description="User ID"),
    gigabytes: int = Body(description="Gigabytes to add to limit"),
    megabytes: int = Body(description="Megabytes to add to limit"),
    _: Any = Depends(basic_auth),
    __: None = Depends(admin_rate_limiter)
) -> Response:
    """
    Add traffic to user limit
    """
    request = AddTrafficUserRequest(
        user_id=user_id,
        gigabytes=gigabytes,
        megabytes=megabytes,
    )
    response = await AddTrafficUserUseCase().execute(request)
    return RestApiInterface.make_response(response)


@router_v1.delete("/user/{user_id}/limit", response_model=APIResponse[AddTrafficUserResponse], tags=["Admin", "User"])
async def remove_limits(
    user_id: UUID = Path(..., description="User ID"),
    _: Any = Depends(basic_auth),
    __: None = Depends(admin_rate_limiter)
) -> Response:
    """
    Remove all limits from user and unsuspend him if needed
    """
    request = RemoveUserLimitsRequest(user_id=user_id)
    response = await RemoveUserLimitsUseCase().execute(request)
    return RestApiInterface.make_response(response)


@router_v1.post("/user/{user_id}/plan", response_model=APIResponse[UserPlanResponse], tags=["Admin", "User"])
async def grant_plan(
    user_id: UUID = Path(..., description="User ID"),
    access_level: str = Body(description="A paid access level of the plans, e.g. basic or premium"),
    days: int = Body(description="How many days the plan lasts"),
    _: Any = Depends(basic_auth),
    __: None = Depends(admin_rate_limiter)
) -> Response:
    """
    Give the user a paid plan by hand (no payment provider involved)
    """
    try:
        request = GrantUserPlanRequest(user_id=user_id, access_level=access_level, days=days)
    except ValueError as error:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(error)) from error
    response = await GrantUserPlanUseCase().execute(request)
    return RestApiInterface.make_response(response)


@router_v1.delete("/user/{user_id}/plan", response_model=APIResponse[UserPlanResponse], tags=["Admin", "User"])
async def revoke_plan(
    user_id: UUID = Path(..., description="User ID"),
    _: Any = Depends(basic_auth),
    __: None = Depends(admin_rate_limiter)
) -> Response:
    """
    Take a hand-given plan back: the free tier and the default traffic package
    """
    request = RevokeUserPlanRequest(user_id=user_id)
    response = await RevokeUserPlanUseCase().execute(request)
    return RestApiInterface.make_response(response)


@router_v1.post("/promo-code", response_model=APIResponse[CreatePromoCodeResponse], tags=["Admin", "Referral"])
async def create_promo_code(
    request_body: CreatePromoCodeRequest,
    _: Any = Depends(basic_auth),
    __: None = Depends(admin_rate_limiter)
) -> Response:
    """
    Create a new promo code for marketing campaigns.

    Promo codes are different from user referral codes:
    - Created by admins for marketing campaigns
    - Can be used multiple times (configurable max_uses)
    - Campaign-based tracking prevents duplicate usage per user
    - Only the new user gets a reward (no referrer reward)

    Use cases:
    - Marketing campaigns: "WELCOME2024"
    - Partnership promotions: "TECHBLOG50"
    - Influencer codes: "STREAMER_VPN"
    - Time-limited offers with expiration dates

    Example:
    ```json
    {
      "code": "VPN_VR",
      "campaign_id": "VPN_VR_QUEST",
      "referred_package_id": "MEDIUM",
      "max_uses": 1000,
      "expires_at": "2025-12-31T23:59:59Z"
    }
    ```
    """
    response = await CreatePromoCodeUseCase().execute(request_body)
    return RestApiInterface.make_response(response)


@router_v1.post("/voucher/batch", response_model=APIResponse[CreateVoucherBatchResponse], tags=["Admin", "Voucher"])
async def create_voucher_batch(
    request_body: CreateVoucherBatchRequest,
    _: Any = Depends(basic_auth),
    __: None = Depends(admin_rate_limiter)
) -> Response:
    """
    Make a batch of one-time voucher keys of a catalogue subscription for a reseller.
    The keys are in this response only; they cannot be listed again.
    """
    response = await CreateVoucherBatchUseCase().execute(request_body)
    return RestApiInterface.make_response(response)


@router_v1.get("/voucher/batch/list", response_model=APIResponse[ListVoucherBatchesResponse], tags=["Admin", "Voucher"])
async def list_voucher_batches(
    _: Any = Depends(basic_auth),
    __: None = Depends(admin_rate_limiter)
) -> Response:
    """
    Every voucher batch, the newest first, with how many keys are active, redeemed and revoked
    """
    response = await ListVoucherBatchesUseCase().execute(ListVoucherBatchesRequest())
    return RestApiInterface.make_response(response)


@router_v1.post("/voucher/batch/{batch_id}/revoke", response_model=APIResponse[VoucherBatchSummary], tags=["Admin", "Voucher"])  # noqa
async def revoke_voucher_batch(
    batch_id: UUID = Path(..., description="Voucher batch id"),
    _: Any = Depends(basic_auth),
    __: None = Depends(admin_rate_limiter)
) -> Response:
    """
    Revoke every key of the batch that is not redeemed yet (redeemed keys keep their subscription)
    """
    response = await RevokeVoucherBatchUseCase().execute(RevokeVoucherBatchRequest(batch_id=batch_id))
    return RestApiInterface.make_response(response)


@router_v1.put("/voucher/batch/{batch_id}/partner", response_model=APIResponse[VoucherBatchSummary], tags=["Admin", "Voucher", "Partner"])  # noqa
async def give_voucher_batch_to_partner(
    batch_id: UUID = Path(..., description="Voucher batch id"),
    campaign_id: str = Body(embed=True, max_length=64, description="The partner campaign, creator_<name>"),
    _: Any = Depends(basic_auth),
    __: None = Depends(admin_rate_limiter)
) -> Response:
    """
    Give the batch to a partner: its keys (active, redeemed, revoked) show in the partner's cabinet, to give away.
    400 (16001) not a partner campaign, 404 (16017) no partner with it, 404 (15005) no batch, 409 (15009) the batch
    is another partner's (take it back first)
    """
    request = GiveVoucherBatchToPartnerRequest(batch_id=batch_id, campaign_id=campaign_id)
    response = await GiveVoucherBatchToPartnerUseCase().execute(request)
    return RestApiInterface.make_response(response)


@router_v1.delete("/voucher/batch/{batch_id}/partner", response_model=APIResponse[VoucherBatchSummary], tags=["Admin", "Voucher", "Partner"])  # noqa
async def take_voucher_batch_from_partner(
    batch_id: UUID = Path(..., description="Voucher batch id"),
    _: Any = Depends(basic_auth),
    __: None = Depends(admin_rate_limiter)
) -> Response:
    """
    Take the batch back from its partner: its keys leave the cabinet; they stay valid (revoke them to stop them)
    """
    request = TakeVoucherBatchFromPartnerRequest(batch_id=batch_id)
    response = await TakeVoucherBatchFromPartnerUseCase().execute(request)
    return RestApiInterface.make_response(response)


@router_v1.post("/voucher/key/revoke", response_model=APIResponse[RevokeVoucherKeyResponse], tags=["Admin", "Voucher"])
async def revoke_voucher_key(
    key: str = Body(embed=True, max_length=64, description="The key (in the body: a path would put it in access logs)"),
    _: Any = Depends(basic_auth),
    __: None = Depends(admin_rate_limiter)
) -> Response:
    """
    Revoke one key that is not redeemed yet
    """
    response = await RevokeVoucherKeyUseCase().execute(RevokeVoucherKeyRequest(key=key))
    return RestApiInterface.make_response(response)


@router_v1.get("/partners/stats", response_model=APIResponse[PartnerStatsResponse], tags=["Admin", "Partner"])
async def partner_stats(
    start: date | None = Query(default=None, description="First day of the period (UTC), with end"),
    end: date | None = Query(default=None, description="Day after the period (UTC), with start"),
    _: Any = Depends(basic_auth),
    __: None = Depends(admin_rate_limiter)
) -> Response:
    """
    Per partner (promo campaign), for [start, end) or else the last full month: accounts that entered its code,
    paying accounts, sales, refunds, net revenue and the partner's share (docs/PARTNERS.md)
    """
    response = await PartnerStatsUseCase().execute(PartnerStatsRequest(start=start, end=end))
    return RestApiInterface.make_response(response)


@router_v1.get("/pool/status", response_model=APIResponse[PoolStatusResponse], tags=["Admin", "Pool"])
async def pool_status(_: Any = Depends(basic_auth)) -> Response:
    """
    Get access pool status for all servers.
    Returns pool levels and health status for monitoring.
    """
    uc = GetPoolStatusUseCase()
    response = await uc.execute()
    return RestApiInterface.make_response(response)


@router_v1.get("/telegram/bot", response_model=APIResponse[TelegramBotStatusResponse], tags=["Admin", "Telegram"])
async def telegram_bot_status(
    _: Any = Depends(basic_auth)
) -> Response:
    """
    The customer bot's webhook as Telegram has it (getWebhookInfo), next to the
    URL this environment expects.
    """
    response = await GetTelegramBotStatusUseCase().execute(GetTelegramBotStatusRequest())
    return RestApiInterface.make_response(response)


@router_v1.post("/telegram/bot", response_model=APIResponse[TelegramBotStatusResponse], tags=["Admin", "Telegram"])
async def telegram_bot_setup(
    drop_pending_updates: bool = Body(default=False, embed=True, description="Discard updates Telegram has queued"),
    force_drop: bool = Body(default=False, embed=True,
                            description="Required to drop queued updates when there are any: they may be payments"),
    _: Any = Depends(basic_auth)
) -> Response:
    """
    Register the customer bot with Telegram: the webhook, the command menu, the
    profile texts and the menu button, whatever Telegram has now (the name only
    where it differs). Start-up does the same where something differs.
    """
    request = ConfigureTelegramBotRequest(drop_pending_updates=drop_pending_updates, force_drop=force_drop)
    response = await ConfigureTelegramBotUseCase().execute(request)
    return RestApiInterface.make_response(response)


@router_v1.post(
    "/telegram/stars/payments/{charge_id}/void",
    response_model=APIResponse[VoidStarsPaymentResponse],
    tags=["Admin", "Telegram"],
)
async def void_stars_payment(
    charge_id: str = Path(..., description="telegram_payment_charge_id of the charge"),
    refunded: bool = Body(default=True, embed=True, description="True: REFUNDED. False: VOID (taken back by hand)"),
    _: Any = Depends(basic_auth)
) -> Response:
    """
    Take a Telegram Stars charge back. With ``refunded`` (default) the Stars are returned to the payer
    (refundStarPayment) first; then the refund is registered in Adapty, whose webhook ends the access.
    """
    request = VoidStarsPaymentRequest(telegram_payment_charge_id=charge_id, refunded=refunded,
                                      refund_in_telegram=refunded)
    response = await VoidStarsPaymentUseCase().execute(request)
    return RestApiInterface.make_response(response)
