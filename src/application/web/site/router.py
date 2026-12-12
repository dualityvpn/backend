from fastapi import APIRouter
from fastapi import Request, Response
from sdk.security.oauth import JWTTokenGetter
from settings import Settings
from application.web.tools import not_found, render

from usecases.api.auth.signup.usecase import SignUpUseCase
from usecases.api.auth.signup.request import ChallengeRequest

from usecases.api.profile.edit.email.usecase import ConfirmEmailChangeUseCase
from usecases.api.profile.edit.email.request import ConfirmEmailChangeRequest

from usecases.api.auth.restore.usecase import ConfirmPasswordResetUseCase
from usecases.api.auth.restore.request import ConfirmPasswordResetRequest

router_v1 = APIRouter(prefix="")
get_token = JWTTokenGetter(secret=Settings.JWT_SECRET)

@router_v1.get("/challenge/{challenge_id}", tags=["Auth"])
async def challenge(request: Request, challenge_id: str) -> Response:
    try:
        _r = ChallengeRequest(challenge_id=challenge_id)
    except ValueError:
        return not_found(request)
    result = await SignUpUseCase().execute(_r)
    if not result.errors:
        return render("_challenge_passed.html", request)
    return not_found(request)


@router_v1.get("/email/confirm/{confirmation_token}", tags=["Profile"])
async def approve_email_change(request: Request, confirmation_token: str) -> Response:
    # Only the button's POST changes the email: a mail scanner opening the link must not.
    return render("_email_change_approve.html", request)


@router_v1.post("/email/confirm/{confirmation_token}", tags=["Profile"])
async def confirm_email_change(request: Request, confirmation_token: str) -> Response:
    _r = ConfirmEmailChangeRequest(confirmation_token=confirmation_token)
    result = await ConfirmEmailChangeUseCase().execute(_r)
    if not result.errors:
        return render("_email_change_confirmed.html", request)
    return not_found(request)


@router_v1.get("/password/confirm/{confirmation_token}", tags=["Auth"])
async def approve_password_reset(request: Request, confirmation_token: str) -> Response:
    # Only the button's POST resets the password: a mail scanner opening the link must not.
    return render("_password_reset_approve.html", request)


@router_v1.post("/password/confirm/{confirmation_token}", tags=["Auth"])
async def confirm_password_reset(request: Request, confirmation_token: str) -> Response:
    _r = ConfirmPasswordResetRequest(confirmation_token=confirmation_token)
    result = await ConfirmPasswordResetUseCase().execute(_r)
    if not result.errors:
        return render("_password_reset_confirmed.html", request)
    return not_found(request)
