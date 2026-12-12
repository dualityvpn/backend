from typing import Annotated
from uuid import UUID
from model.account import AccessScopes, UserDevice

from fastapi import APIRouter, Body, Security, Response, Depends, Header
from fastapi.security import OAuth2PasswordRequestForm

from sdk.web.rest.response import APIResponse, RestApiInterface
from sdk.security.oauth import JWTTokenGetter
from sdk.security.model import Token
from sdk.security.rate_limiter import auth_rate_limiter, refresh_rate_limiter

from settings import Settings

from usecases.api.auth.signup.request import SignUpRequest
from usecases.api.auth.signup.usecase import SignUpUseCase
from usecases.api.auth.signup.response import SignUpResponse

from usecases.api.auth.login.request import LoginRequest
from usecases.api.auth.login.response import LoginResponse
from usecases.api.auth.login.usecase import LoginUseCase

from usecases.api.auth.refresh.request import RefreshTokenRequest
from usecases.api.auth.refresh.response import RefreshTokenResponse
from usecases.api.auth.refresh.usecase import RefreshTokenUseCase

from usecases.api.auth.restore.request import RestorePasswordRequest
from usecases.api.auth.restore.usecase import RestorePasswordUseCase
from usecases.api.auth.restore.response import RestorePasswordResponse

from usecases.api.auth.firebase_auth.request import FirebaseLoginRequest
from usecases.api.auth.firebase_auth.response import FirebaseLoginResponse
from usecases.api.auth.firebase_auth.usecase import FirebaseLoginUseCase

from usecases.api.auth.telegram_auth.request import TelegramLoginRequest
from usecases.api.auth.telegram_auth.response import TelegramLoginResponse
from usecases.api.auth.telegram_auth.usecase import TelegramLoginUseCase

from usecases.api.auth.magic_link import (
    GenerateMagicLinkUseCase,
    VerifyMagicLinkUseCase,
    GenerateMagicLinkRequest,
    VerifyMagicLinkRequest,
    GenerateMagicLinkResponse,
)


router_v1 = APIRouter(prefix="/v1/auth")
get_token = JWTTokenGetter(secret=Settings.JWT_SECRET)

tags_metadata = [
    {
        "name": "Auth",
        "description": "User auth methods",
    }
]


@router_v1.post("/signUp", response_model=APIResponse[SignUpResponse], tags=["Auth"])
async def sign_up(
        password: str = Body(description="Plain text password"),
        email: str = Body(description="Email address, used as username in Oauth2 password flow"),
        is_accepted_privacy_policy: bool = Body(default=False, description="Privacy policy accepted"),
        is_accepted_tos: bool = Body(default=False, description="Is accepted terms of use"),
        fist_name: str | None = Body(default=None, description="Fist name"),
        last_name: str | None = Body(default=None, description="Last name"),
        device: UserDevice | None = Body(default=None, description="User device"),
        referral_code: str | None = Body(default=None, description="Optional referral code"),
        referrer_user_id: UUID | None = Body(default=None, description="Optional referrer user ID"),
        user_agent: Annotated[str | None, Header()] = "Unknown",
        _: None = Depends(auth_rate_limiter)
) -> Response:
    request = SignUpRequest(
        password=password,
        email=email,
        is_accepted_privacy_policy=is_accepted_privacy_policy,
        is_accepted_tos=is_accepted_tos,
        first_name=fist_name,
        last_name=last_name,
        device=device,
        referral_code=referral_code,
        referrer_user_id=referrer_user_id,
        fingerprint=user_agent
    )
    uc = SignUpUseCase()
    response = await uc.execute(request)
    return RestApiInterface.make_response(response)


@router_v1.post("/login", response_model=APIResponse[LoginResponse], tags=["Auth"])
async def login(
        form_data: Annotated[OAuth2PasswordRequestForm, Depends()],
        user_agent: Annotated[str | None, Header()] = "Unknown",
        _: None = Depends(auth_rate_limiter)
) -> Response:
    request = LoginRequest(email=form_data.username, password=form_data.password, fingerprint=user_agent)
    uc = LoginUseCase()
    response = await uc.execute(request)
    return RestApiInterface.make_response(response)


@router_v1.post("/refresh", response_model=APIResponse[RefreshTokenResponse], tags=["Auth"])
async def refresh(
        token: Token = Security(get_token, scopes=[AccessScopes.refresh_scope.value]),
        _: None = Depends(refresh_rate_limiter)
) -> Response:
    """
    Get new access token and refresh token, providing valid refresh token
    """
    request = RefreshTokenRequest(token=token)
    uc = RefreshTokenUseCase()
    response = await uc.execute(request)
    return RestApiInterface.make_response(response)


@router_v1.post("/restore", response_model=APIResponse[RestorePasswordResponse], tags=["Auth"])
async def restore(
        email: str = Body(description="User email address", embed=True),
        _: None = Depends(auth_rate_limiter)
) -> Response:
    """
    Start restore access flow
    """
    request = RestorePasswordRequest(email=email)
    uc = RestorePasswordUseCase()
    response = await uc.execute(request)
    return RestApiInterface.make_response(response)


@router_v1.post("/login/firebase", response_model=APIResponse[FirebaseLoginResponse], tags=["Auth"])
async def firebase_login(
        id_token: str = Body(description="firebase id token", embed=True),
        fingerprint: str | None = Body(description="device fingerprint", embed=True, default=None),
        referral_code: str | None = Body(description="Optional referral code", embed=True, default=None),
        referrer_user_id: UUID | None = Body(description="Optional referrer user ID", embed=True, default=None),
        _: None = Depends(auth_rate_limiter)
) -> Response:
    request = FirebaseLoginRequest(
        id_token=id_token,
        fingerprint=fingerprint,
        referral_code=referral_code,
        referrer_user_id=referrer_user_id
    )
    uc = FirebaseLoginUseCase()
    response = await uc.execute(request)
    return RestApiInterface.make_response(response)


@router_v1.post("/login/telegram", response_model=APIResponse[TelegramLoginResponse], tags=["Auth"])
async def telegram_login(
        init_data: str = Body(description="Telegram.WebApp.initData, exactly as the Mini App received it"),
        fingerprint: str | None = Body(description="device fingerprint", default=None),
        is_accepted_tos: bool = Body(default=False, description="The user accepted the terms of service"),
        is_accepted_privacy_policy: bool = Body(default=False, description="The user accepted the privacy policy"),
        is_accepted_bandwidth_policy: bool = Body(default=False, description="The user accepted the bandwidth policy"),
        _: None = Depends(auth_rate_limiter)
) -> Response:
    """
    Login with Telegram. Validates the Mini App initData against the customer
    bot token, finds or creates the account, returns the normal token pair.

    A policy flag sent as true is recorded; false or omitted changes nothing.
    """
    request = TelegramLoginRequest(
        init_data=init_data,
        fingerprint=fingerprint,
        is_accepted_tos=is_accepted_tos,
        is_accepted_privacy_policy=is_accepted_privacy_policy,
        is_accepted_bandwidth_policy=is_accepted_bandwidth_policy,
    )
    uc = TelegramLoginUseCase()
    response = await uc.execute(request)
    return RestApiInterface.make_response(response)


@router_v1.post(
    "/magic-link/generate",
    response_model=APIResponse[GenerateMagicLinkResponse],
    tags=["Auth"]
)
async def generate_magic_link(
    token: Token = Security(get_token, scopes=[AccessScopes.profile_read.value])
) -> Response:
    """
    Generate a magic link for mobile-to-web authentication.
    Requires valid access token. Returns one-time token that expires in 5 minutes.
    """
    request = GenerateMagicLinkRequest(
        user_id=token.user_id,
        fingerprint="mobile_to_web"
    )
    uc = GenerateMagicLinkUseCase()
    response = await uc.execute(request)
    return RestApiInterface.make_response(response)


@router_v1.post(
    "/magic-link/verify",
    response_model=APIResponse[LoginResponse],
    tags=["Auth"]
)
async def verify_magic_link(
    magic_token: str = Body(description="One-time magic link token", embed=True),
    _: None = Depends(auth_rate_limiter)
) -> Response:
    """
    Verify magic link and exchange for access tokens.
    No authentication required - the magic_token itself is the auth.
    """
    request = VerifyMagicLinkRequest(magic_token=magic_token)
    uc = VerifyMagicLinkUseCase()
    response = await uc.execute(request)
    return RestApiInterface.make_response(response)
