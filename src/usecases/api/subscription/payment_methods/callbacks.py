"""The callbacks of a payment method's provider: the provider reads one, the ledger applies what it says."""
from typing import Self

from model.payments.external import ExternalPayment
from sdk.usecase.use_case import BaseUseCase, BaseUseCaseResponse

from .exceptions import PaymentCallbackNotTaken
from .ledger import ExternalPaymentLedger
from .models import ProcessPaymentCallbackRequest, ProcessPaymentCallbackResponse
from .protocol import PaymentCallback, PaymentNotice
from .providers import PaymentProviders


class ProcessPaymentCallbackUseCase(BaseUseCase):
    """
    A request to a method's callback address, handed to the method's provider as it came. 404 (17003) without a
    provider; the provider's refusal (17004) when the request is not its own; the ledger's errors otherwise.
    """

    async def __execute__(
            self: Self, request: ProcessPaymentCallbackRequest,
    ) -> BaseUseCaseResponse[ProcessPaymentCallbackResponse]:
        provider = PaymentProviders.of(request.method_id)
        if provider is None:
            raise PaymentCallbackNotTaken()
        notice: PaymentNotice = await provider.notice(PaymentCallback(headers=request.headers, body=request.body))
        payment: ExternalPayment = await ExternalPaymentLedger().apply(request.method_id, notice)
        self.logger.info("external payment %s: %s reported, now %s", payment.uuid, notice.outcome.value,
                         payment.status.value)
        return BaseUseCaseResponse(ProcessPaymentCallbackResponse(status=payment.status.value))
