"""The payment methods of the catalogue outside the stores and Stripe: their prices, and the start of a payment."""
from typing import Self

from uuid import uuid4

from duality_config.catalog import InstalledConfig, PaymentMethod

from model.account import UserAccount
from model.account.account import is_deliverable_email
from model.payments.external import ExternalPayment
from sdk.usecase import ApplicationError
from sdk.usecase.use_case import BaseUseCase, BaseUseCaseResponse
from usecases.api.auth.base import BaseAuthUseCase

from . import payments
from .exceptions import PaymentMethodNotSold, PaymentMethodUnavailable
from .models import (
    ListPaymentMethodsRequest,
    ListPaymentMethodsResponse,
    PaymentMethodOffer,
    PaymentMethodPrice,
    StartExternalPaymentRequest,
    StartExternalPaymentResponse,
)
from .protocol import Buyer, CheckoutOrder, CheckoutSession
from .providers import PaymentProviders


class ListPaymentMethodsUseCase(BaseUseCase):
    """Every method of the catalogue that sells a product, with its prices and whether it can be paid with."""

    async def __execute__(
            self: Self, request: ListPaymentMethodsRequest,
    ) -> BaseUseCaseResponse[ListPaymentMethodsResponse]:
        offers = [self.offer(method, request.language_code) for method in InstalledConfig.payment_methods()]
        return BaseUseCaseResponse(ListPaymentMethodsResponse([offer for offer in offers if offer.prices]))

    @staticmethod
    def offer(method: PaymentMethod, language_code: str | None) -> PaymentMethodOffer:
        prices = [
            PaymentMethodPrice(product_id=product.config_product_id, access_level=product.access_level,
                               period_months=product.period_months, price=price.price, currency=price.currency)
            for product in InstalledConfig.catalog().get_external_products(method.id)
            if (price := product.external_price(method.id))
        ]
        return PaymentMethodOffer(method_id=method.id, label=method.label(language_code),
                                  available=PaymentProviders.of(method.id) is not None, prices=prices)


class StartExternalPaymentUseCase(BaseUseCase):
    """The address where the account pays for a product with a method; refused while no provider takes the method."""

    async def __execute__(
            self: Self, request: StartExternalPaymentRequest,
    ) -> BaseUseCaseResponse[StartExternalPaymentResponse]:
        product = InstalledConfig.catalog().get_external_product(request.method_id, request.product_id)
        price = product.external_price(request.method_id) if product else None
        if price is None:
            raise PaymentMethodNotSold()
        provider = PaymentProviders.of(request.method_id)
        if provider is None:
            raise PaymentMethodUnavailable()
        user: UserAccount | None = await BaseAuthUseCase.find_user_by_uuid(request.user_id)
        if user is None:
            raise ApplicationError(status=404, message="User not found")
        order = CheckoutOrder(reference=uuid4(), product=product, price=price,
                              buyer=Buyer(account_id=user.uuid, telegram_id=user.telegram_id,
                                          email=user.email if is_deliverable_email(user.email) else None))
        session: CheckoutSession = await provider.checkout(order)
        # Recorded once the provider has made the payment: its callbacks name it by the provider's id.
        await payments.create(ExternalPayment(
            uuid=order.reference, method_id=request.method_id, external_id=session.external_id, user_id=user.uuid,
            product_id=request.product_id, amount=price.price, currency=price.currency,
        ))
        self.logger.info("external payment started: method=%s product=%s payment=%s", request.method_id,
                         request.product_id, order.reference, extra={"user_id": str(request.user_id)})
        return BaseUseCaseResponse(StartExternalPaymentResponse(payment_url=session.payment_url))
