from fastapi import APIRouter, Body, Response, Security

from model.account import AccessScopes
from sdk.security.model import Token
from sdk.security.oauth import JWTTokenGetter
from sdk.security.rate_limiter import voucher_redeem_rate_limiter
from sdk.web.rest.response import APIResponse, RestApiInterface
from settings import Settings
from usecases.api.code.models import TYPED_CODE_MAX_LENGTH, RedeemCodeRequest, RedeemCodeResponse
from usecases.api.code.redeem import RedeemCodeUseCase
from usecases.api.partner.follower_discount import (FollowerDiscountRequest, FollowerDiscountResponse,
                                                    FollowerDiscountUseCase)

router_v1 = APIRouter(prefix="/v1/code")
get_token = JWTTokenGetter(secret=Settings.JWT_SECRET)

tags_metadata = [
    {
        "name": "Code",
        "description": "One field for every code: a voucher key, a referral code or a promo code",
    }
]


@router_v1.post("/redeem", response_model=APIResponse[RedeemCodeResponse], tags=["Code"])
async def redeem_code(
    code: str = Body(embed=True, max_length=TYPED_CODE_MAX_LENGTH,
                     description="As typed: XXXX-XXXX-XXXX-XXXX is a voucher key, anything else a referral or promo code"),
    token: Token = Security(get_token, scopes=[AccessScopes.profile_read.value])
) -> Response:
    """
    Redeem a typed code: `redeemed.kind` says what it was (`voucher` or `referral`), and the rest is what
    `/v1/voucher/redeem` or `/v1/referral/apply` answers; so are their refusals.
    Counted with voucher redemptions per account (RATE_LIMIT_VOUCHER_REDEEM_*): one field, one limit.
    """
    await voucher_redeem_rate_limiter.hit(str(token.user_id))
    request = RedeemCodeRequest(user_id=token.user_id, code=code)
    response = await RedeemCodeUseCase().execute(request)
    return RestApiInterface.make_response(response)


@router_v1.get("/discount", response_model=APIResponse[FollowerDiscountResponse], tags=["Code"])
async def follower_discount(
    token: Token = Security(get_token, scopes=[AccessScopes.profile_read.value])
) -> Response:
    """
    The discount a partner's code gives the account on its first paid purchase (the catalogue's
    `partners.followerDiscount`): `active`, the `percent`, until when (`expires_at`) and the id of the offer on each
    payment rail (null: that rail sells at the full price). `active` false: no discount, the rest empty.
    """
    response = await FollowerDiscountUseCase().execute(FollowerDiscountRequest(user_id=token.user_id))
    return RestApiInterface.make_response(response)
