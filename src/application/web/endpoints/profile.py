from model.account import AccessScopes
from model.account.account import DevicePlatform

from fastapi import APIRouter, Body, Security, Response

from sdk.web.rest.response import APIResponse, RestApiInterface
from sdk.security.oauth import JWTTokenGetter
from sdk.security.model import Token

from settings import Settings

from usecases.api.auth.logout.request import LogoutRequest
from usecases.api.auth.logout.usecase import LogoutUseCase
from usecases.api.auth.logout.response import LogoutResponse

from usecases.api.profile.get.request import GetProfileRequest
from usecases.api.profile.get.response import GetProfileResponse
from usecases.api.profile.get.usecase import GetProfileUseCase

from usecases.api.profile.limits.request import GetLimitsRequest
from usecases.api.profile.limits.response import GetLimitsResponse
from usecases.api.profile.limits.usecase import GetLimitsUseCase

from usecases.api.profile.edit.password.request import ChangePasswordRequest
from usecases.api.profile.edit.password.response import ChangePasswordResponse
from usecases.api.profile.edit.password.usecase import ChangePasswordUseCase

from usecases.api.profile.edit.deactivate.request import DeactivateAccountRequest
from usecases.api.profile.edit.deactivate.response import DeactivateAccountResponse
from usecases.api.profile.edit.deactivate.usecase import DeactivateAccountUseCase

from usecases.api.profile.edit.email.request import ChangeEmailRequest
from usecases.api.profile.edit.email.response import ChangeEmailResponse
from usecases.api.profile.edit.email.usecase import ChangeEmailUseCase

from usecases.api.profile.device.request import AddDeviceIDRequest
from usecases.api.profile.device.response import AddDeviceIDResponse
from usecases.api.profile.device.usecase import AddDeviceIDUseCase

from usecases.api.profile.privacy.usecase import AcceptTermsUseCase
from usecases.api.profile.privacy.request import AcceptTermsRequest
from usecases.api.profile.privacy.response import AcceptTermsResponse


router_v1 = APIRouter(prefix="/v1/profile")
get_token = JWTTokenGetter(secret=Settings.JWT_SECRET)


tags_metadata = [
    {
        "name": "Profile",
        "description": "Profile management",
    }
]


@router_v1.get("", response_model=APIResponse[GetProfileResponse], tags=["Profile"])
async def get(
        token: Token = Security(get_token, scopes=[AccessScopes.profile_read.value])
) -> Response:
    """
    User profile info
    """
    request = GetProfileRequest(token=token)
    uc = GetProfileUseCase()
    response = await uc.execute(request)
    return RestApiInterface.make_response(response)


@router_v1.get("/limits", response_model=APIResponse[GetLimitsResponse], tags=["Profile"])
async def get_limits(
        token: Token = Security(get_token, scopes=[AccessScopes.profile_read.value])
) -> Response:
    """
    User traffic limits
    """
    request = GetLimitsRequest(token=token)
    uc = GetLimitsUseCase()
    response = await uc.execute(request)
    return RestApiInterface.make_response(response)


@router_v1.delete("", response_model=APIResponse[DeactivateAccountResponse], tags=["Profile"])
async def delete(
        token: Token = Security(get_token, scopes=[AccessScopes.profile_write.value])
) -> Response:
    """
    User account deactivation handle
    """
    request = DeactivateAccountRequest(token=token)
    uc = DeactivateAccountUseCase()
    response = await uc.execute(request)
    return RestApiInterface.make_response(response)


@router_v1.post("/device", response_model=APIResponse[AddDeviceIDResponse], tags=["Profile"])
async def acknowledge_device(
        platform: DevicePlatform = Body(description="Device platform"),
        device_id: str = Body(description="Device id"),
        token: Token = Security(get_token, scopes=[AccessScopes.profile_write.value]),
) -> Response:
    request = AddDeviceIDRequest(token=token, platform=platform, device_id=device_id)
    uc = AddDeviceIDUseCase()
    response = await uc.execute(request)
    return RestApiInterface.make_response(response)


@router_v1.post("/logout", response_model=APIResponse[LogoutResponse], tags=["Auth"])
async def logout(
        token: Token = Security(get_token, scopes=[AccessScopes.profile_write.value]) # noqa
) -> Response:
    request = LogoutRequest(token=token)
    uc = LogoutUseCase()
    response = await uc.execute(request)
    return RestApiInterface.make_response(response)


@router_v1.patch("/settings/password", response_model=APIResponse[ChangePasswordResponse], tags=["Profile"])
async def change_password(
        current_password: str = Body(description="Current password"),
        new_password: str = Body(default="New password"),
        confirm_password: str = Body(default="Repeat/Confirm new password"),
        token: Token = Security(get_token, scopes=[AccessScopes.profile_write.value])
) -> Response:
    request = ChangePasswordRequest(
        token=token,
        password=current_password,
        new_password=new_password,
        confirm_password=confirm_password
    )
    uc = ChangePasswordUseCase()
    response = await uc.execute(request)
    return RestApiInterface.make_response(response)


@router_v1.patch("/settings/email", response_model=APIResponse[ChangeEmailResponse], tags=["Profile"])
async def change_email(
        email: str = Body(description="New email", embed=True),
        token: Token = Security(get_token, scopes=[AccessScopes.profile_write.value])
) -> Response:
    request = ChangeEmailRequest(token=token, email=email)
    uc = ChangeEmailUseCase()
    response = await uc.execute(request)
    return RestApiInterface.make_response(response)


@router_v1.post("/acceptPolicy", response_model=APIResponse[AcceptTermsResponse], tags=["Auth"])
async def accept_policy(
        is_accepted_tos: bool = Body(description="Is accepted terms of service"),
        is_accepted_privacy_policy: bool = Body(description="Is accepted privacy policy"),
        is_accepted_bandwidth_policy: bool = Body(description="Is accepted bandwidth policy"),
        token: Token = Security(get_token, scopes=[AccessScopes.profile_write.value])
) -> Response:
    """Accept TOS / Eula / policies"""
    request = AcceptTermsRequest(
        is_accepted_privacy_policy=is_accepted_privacy_policy,
        is_accepted_tos=is_accepted_tos,
        is_accepted_bandwidth_policy=is_accepted_bandwidth_policy,
        token=token
    )
    uc = AcceptTermsUseCase()
    response = await uc.execute(request)
    return RestApiInterface.make_response(response)


@router_v1.patch("/settings/notifications", response_model=APIResponse[LogoutResponse], tags=["Profile"])
async def manage_notifications(
        token: Token = Security(get_token, scopes=[AccessScopes.profile_write.value])
) -> Response:
    """ NOT IMPLEMENTED"""
    pass
    # return RestApiInterface.make_response(response)
