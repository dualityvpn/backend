"""The customer bot's webhook (authenticated by its secret) and the Mini App's endpoints, under /v1/telegram."""
import secrets
from typing import Annotated

from fastapi import APIRouter, Body, Depends, Header, HTTPException, Response, Security, status

from model.account import AccessScopes
from sdk.security.model import Token
from sdk.security.oauth import JWTTokenGetter
from sdk.security.telegram_webhook_secret import is_usable_webhook_secret
from sdk.web.rest.response import APIResponse, RestApiInterface

from settings import Settings

from usecases.api.subscription.telegram_stars.models import (
    CreateStarsInvoiceRequest,
    CreateStarsInvoiceResponse,
    ListStarsProductsRequest,
    ListStarsProductsResponse,
)
from usecases.api.subscription.telegram_stars.purchase import (
    CreateStarsInvoiceUseCase,
    ListStarsProductsUseCase,
)
from usecases.api.telegram_bot.models import HandleTelegramUpdateRequest
from usecases.api.telegram_bot.webhook import HandleTelegramUpdateUseCase


webhook_router_v1 = APIRouter(prefix="/v1/telegram")
mini_app_router_v1 = APIRouter(prefix="/v1/telegram")
get_token = JWTTokenGetter(secret=Settings.JWT_SECRET)

tags_metadata = [
    {
        "name": "Telegram bot",
        "description": "The customer bot's webhook (called by Telegram)",
    },
    {
        "name": "Telegram Mini App",
        "description": "Endpoints of the Mini App user (access token required)",
    },
]


def telegram_webhook_auth(
        x_telegram_bot_api_secret_token: Annotated[str | None, Header()] = None,
) -> None:
    """Only Telegram knows the webhook's secret; while the setting is not usable every request is refused."""
    expected: str = str(Settings.TELEGRAM_WEBHOOK_SECRET or "")
    presented: str = x_telegram_bot_api_secret_token or ""
    if not is_usable_webhook_secret(expected):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid webhook secret")
    if not secrets.compare_digest(presented.encode("utf-8"), expected.encode("utf-8")):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid webhook secret")


@webhook_router_v1.post("/webhook", tags=["Telegram bot"])
async def telegram_webhook(
        update: dict = Body(description="A Bot API Update"),
        _: None = Depends(telegram_webhook_auth),
) -> Response:
    """
    An update of the customer bot. Answers 200 with an empty body for every
    update that was dealt with, handled or ignored; Telegram delivers an update
    again only after a non-2xx answer, which is given for exactly two cases: a
    paid charge whose grant failed for a passing reason, and an update another
    request is handling at this moment.
    """
    response = await HandleTelegramUpdateUseCase().execute(HandleTelegramUpdateRequest(update=update))
    if not bool(response):
        # Nothing about the failure goes back to the caller.
        return Response(status_code=status.HTTP_503_SERVICE_UNAVAILABLE)
    return Response(status_code=status.HTTP_200_OK)


@mini_app_router_v1.get(
    "/stars/products",
    response_model=APIResponse[ListStarsProductsResponse],
    tags=["Telegram Mini App"],
)
async def stars_products(
        token: Token = Security(get_token, scopes=[AccessScopes.profile_read.value]),
) -> Response:
    """
    The products sold for Telegram Stars and their prices (from duality-config). `offer_price_stars`: the account
    holds a partner follower's discount, and its invoice is one period at that price, paid once.
    """
    uc = ListStarsProductsUseCase()
    response = await uc.execute(ListStarsProductsRequest(user_id=token.user_id))
    return RestApiInterface.make_response(response)


@mini_app_router_v1.post(
    "/stars/invoice",
    response_model=APIResponse[CreateStarsInvoiceResponse],
    tags=["Telegram Mini App"],
)
async def stars_invoice(
        product_id: str = Body(description="Product id from the Stars price list", embed=True),
        token: Token = Security(get_token, scopes=[AccessScopes.profile_write.value]),
) -> Response:
    """
    An invoice link for `Telegram.WebApp.openInvoice`, for the account of the
    access token. 200 with `ok: true` and `invoice_link`, or `ok: false` with
    the `reason` and `message` of a pre-checkout refusal (nothing is charged).
    """
    request = CreateStarsInvoiceRequest(token=token, product_id=product_id)
    uc = CreateStarsInvoiceUseCase()
    response = await uc.execute(request)
    return RestApiInterface.make_response(response)
