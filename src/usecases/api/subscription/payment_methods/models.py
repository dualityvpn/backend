from uuid import UUID

from pydantic import Field

from sdk.usecase import BaseUseCaseRequest
from sdk.usecase.response import BaseUseCaseResponseData, BaseUseCaseResponseRootData


class ListPaymentMethodsRequest(BaseUseCaseRequest):
    language_code: str | None = Field(
        default=None, description="The buyer's language: the labels are in it, in English where the catalogue has none"
    )


class PaymentMethodPrice(BaseUseCaseResponseData):
    product_id: str = Field(description="duality-config product id")
    access_level: str
    period_months: int = Field(description="Subscription period; 0 for a one-time product")
    price: float = Field(description="Price of one period with the method")
    currency: str = Field(description="ISO 4217 currency of the price")


class PaymentMethodOffer(BaseUseCaseResponseData):
    method_id: str = Field(description="Id of the method in the catalogue")
    label: str = Field(description="Name of the method in the buyer's language")
    available: bool = Field(description="A provider takes its payments; false: shown, not payable yet")
    prices: list[PaymentMethodPrice] = Field(description="The products sold with the method, in catalogue order")


class ListPaymentMethodsResponse(BaseUseCaseResponseRootData):
    root: list[PaymentMethodOffer]


class StartExternalPaymentRequest(BaseUseCaseRequest):
    user_id: UUID
    method_id: str
    product_id: str = Field(description="duality-config product id, from the method's prices")


class StartExternalPaymentResponse(BaseUseCaseResponseData):
    payment_url: str = Field(description="Where the buyer pays")


class ProcessPaymentCallbackRequest(BaseUseCaseRequest):
    method_id: str
    headers: dict[str, str] = Field(description="The request's headers, names in lower case")
    body: bytes = Field(description="The request's body as it came")


class ProcessPaymentCallbackResponse(BaseUseCaseResponseData):
    status: str = Field(description="The payment's status after the callback")
