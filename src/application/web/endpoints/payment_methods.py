"""The payment methods of the catalogue outside the stores and Stripe, under /v1/payments/methods."""
from fastapi import APIRouter, Body, Path, Query, Request, Response, Security

from model.account import AccessScopes
from sdk.security.model import Token
from sdk.security.oauth import JWTTokenGetter
from sdk.web.rest.response import APIResponse, RestApiInterface

from settings import Settings

from usecases.api.subscription.payment_methods.callbacks import ProcessPaymentCallbackUseCase
from usecases.api.subscription.payment_methods.methods import ListPaymentMethodsUseCase, StartExternalPaymentUseCase
from usecases.api.subscription.payment_methods.models import (
    ListPaymentMethodsRequest,
    ListPaymentMethodsResponse,
    ProcessPaymentCallbackRequest,
    ProcessPaymentCallbackResponse,
    StartExternalPaymentRequest,
    StartExternalPaymentResponse,
)


router_v1 = APIRouter(prefix="/v1/payments/methods")
get_token = JWTTokenGetter(secret=Settings.JWT_SECRET)

tags_metadata = [
    {
        "name": "Payment methods",
        "description": "Ways to pay outside the app stores and Stripe, from the catalogue (access token required)",
    }
]


@router_v1.get("", response_model=APIResponse[ListPaymentMethodsResponse], tags=["Payment methods"])
async def payment_methods(
        language: str | None = Query(default=None, description="Language of the labels (en, ru, ...)"),
        token: Token = Security(get_token, scopes=[AccessScopes.profile_read.value]),
) -> Response:
    """
    The methods that sell a product, with the products' prices. `available` false: the method is shown and cannot be
    paid with yet (no provider is installed for it); the client tells the buyer so.
    """
    response = await ListPaymentMethodsUseCase().execute(ListPaymentMethodsRequest(language_code=language))
    return RestApiInterface.make_response(response)


@router_v1.post(
    "/{method_id}/checkout", response_model=APIResponse[StartExternalPaymentResponse], tags=["Payment methods"],
)
async def payment_method_checkout(
        method_id: str = Path(description="Id of the method, from the list"),
        product_id: str = Body(description="Product id from the method's prices", embed=True),
        token: Token = Security(get_token, scopes=[AccessScopes.profile_write.value]),
) -> Response:
    """
    Where the account of the access token pays for the product with the method. 404 (17001): the method does not sell
    the product; 503 (17002): the method is temporarily unavailable.
    """
    request = StartExternalPaymentRequest(user_id=token.user_id, method_id=method_id, product_id=product_id)
    response = await StartExternalPaymentUseCase().execute(request)
    return RestApiInterface.make_response(response)


@router_v1.post(
    "/{method_id}/callback", response_model=APIResponse[ProcessPaymentCallbackResponse], tags=["Payment methods"],
)
async def payment_method_callback(
        request: Request,
        method_id: str = Path(description="Id of the method whose provider sends the callback"),
) -> Response:
    """
    Where the provider of a method reports what happened to its payments (the address set in the provider's account).
    The request goes to the provider as it came: the provider tells its own requests by their headers. 200 when
    the report is taken; 404 (17003) without a provider for the method; 401 (17004) a request the provider refuses;
    404 (17005) an unknown payment, 409 (17006) one the report does not match, 503 (17007) not registered yet: the
    provider sends it again.
    """
    callback = ProcessPaymentCallbackRequest(method_id=method_id, headers=dict(request.headers),
                                             body=await request.body())
    response = await ProcessPaymentCallbackUseCase().execute(callback)
    return RestApiInterface.make_response(response)
