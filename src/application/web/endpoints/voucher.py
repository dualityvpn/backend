from fastapi import APIRouter, Body, Response, Security

from model.account import AccessScopes
from sdk.security.model import Token
from sdk.security.oauth import JWTTokenGetter
from sdk.security.rate_limiter import voucher_redeem_rate_limiter
from sdk.web.rest.response import APIResponse, RestApiInterface
from settings import Settings
from usecases.api.voucher.models import RedeemVoucherRequest, RedeemVoucherResponse
from usecases.api.voucher.redeem import RedeemVoucherUseCase

router_v1 = APIRouter(prefix="/v1/voucher")
get_token = JWTTokenGetter(secret=Settings.JWT_SECRET)

tags_metadata = [
    {
        "name": "Voucher",
        "description": "Activation keys sold by resellers",
    }
]


@router_v1.post("/redeem", response_model=APIResponse[RedeemVoucherResponse], tags=["Voucher"])
async def redeem_voucher(
    key: str = Body(embed=True, max_length=64, description="XXXX-XXXX-XXXX-XXXX; dashes and case do not matter"),
    token: Token = Security(get_token, scopes=[AccessScopes.profile_read.value])
) -> Response:
    """
    Redeem a voucher key once: the account gets the subscription of the key's product.
    Limited per account (RATE_LIMIT_VOUCHER_REDEEM_*), whatever RATE_LIMIT_ENABLED says.
    """
    await voucher_redeem_rate_limiter.hit(str(token.user_id))
    request = RedeemVoucherRequest(user_id=token.user_id, key=key)
    response = await RedeemVoucherUseCase().execute(request)
    return RestApiInterface.make_response(response)
