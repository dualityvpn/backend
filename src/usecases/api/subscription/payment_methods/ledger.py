"""
What a provider's callback does to the payment it names: the period it pays is registered in Adapty once (its webhook
then writes the tier, as for every purchase made outside the app stores), a full refund is registered on the same
transaction (which ends that tier), and what an operator must look at (a refund, a review, a payment that does not
match) is alerted. Callbacks may repeat and come in any order: each one is decided from the payment as stored.
"""
import logging
import math
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime

from adapters.adapty.models import SetTransactionResponse, SubscriptionTerms
from adapters.telegram import get_herald
from adapters.telegram.alert import alert
from duality_config.catalog import CatalogEntry, InstalledConfig, PaymentMethod
from model.payments.external import ExternalPayment, ExternalPaymentStatus
from sdk.datetimes import add_months, as_utc
from sdk.lock import Lock
from usecases.api.subscription.adapty_purchase import (access_level_expiry, adapty_client, adapty_transaction_id,
                                                       register_external_purchase)
from usecases.storage.lock import DMELock

from . import payments
from .exceptions import ExternalPaymentMismatch, ExternalPaymentNotRegistered, ExternalPaymentUnknown
from .protocol import PaymentNotice, PaymentOutcome

logger = logging.getLogger(__name__)

# How long a callback waits for another one of the same payment, seconds.
PAYMENT_LOCK_WAIT = 15
# Amounts within this are the same (a float through JSON).
SAME_AMOUNT = 0.005
# The statuses a payment reported paid moves on from; a refunded or reviewed one keeps its status.
PAID_FROM = frozenset({ExternalPaymentStatus.PENDING, ExternalPaymentStatus.FAILED, ExternalPaymentStatus.DISPUTED})


def payment_lock(method_id: str, external_id: str) -> Lock:
    """One callback of a payment at a time: a provider sends them in parallel."""
    return DMELock.create_lock(resource=f"externalPayment:{method_id}:{external_id}", timeout=60, blocking=True,
                               blocking_timeout=PAYMENT_LOCK_WAIT)


def period_terms(payment: ExternalPayment, product: CatalogEntry, paid_at: datetime) -> SubscriptionTerms | None:
    """One non-renewing period of the product from ``paid_at``; None for a one-time product."""
    if not product.period_months:
        return None
    return SubscriptionTerms(original_transaction_id=payment.external_id, originally_purchased_at=paid_at,
                             expires_at=add_months(paid_at, product.period_months), renews=False)


class ExternalPaymentLedger:
    """Applies a provider's notices to the payments of a method."""

    async def apply(self, method_id: str, notice: PaymentNotice) -> ExternalPayment:
        """
        Returns:
            The payment as it is now

        Raises:
            ExternalPaymentUnknown: The method has no such payment (404: the provider repeats the callback)
            ExternalPaymentMismatch: The notice does not match the payment; nothing is changed (alerted)
            ExternalPaymentNotRegistered: Adapty did not take the period or the refund; nothing is changed
        """
        async with payment_lock(method_id, notice.external_id) as _lock:
            assert await _lock.owned()
            payment: ExternalPayment | None = await payments.find(method_id, notice.external_id)
            if payment is None:
                logger.warning("external payment: a callback of method %s names an unknown payment %s", method_id,
                               notice.external_id)
                raise ExternalPaymentUnknown()
            await self.check(payment, notice)
            if payment.status == ExternalPaymentStatus.REFUNDED:
                logger.info("external payment %s: refunded before, %s changes nothing", payment.uuid,
                            notice.outcome.value)
                return payment
            steps: dict[PaymentOutcome, Callable[[ExternalPayment, PaymentNotice], Awaitable[None]]] = {
                PaymentOutcome.PENDING: self.pending,
                PaymentOutcome.PAID: self.paid,
                PaymentOutcome.NOT_PAID: self.not_paid,
                PaymentOutcome.PARTIALLY_REFUNDED: self.partially_refunded,
                PaymentOutcome.DISPUTED: self.disputed,
                PaymentOutcome.REFUNDED: self.refunded,
            }
            await steps[notice.outcome](payment, notice)
            return payment

    @staticmethod
    async def check(payment: ExternalPayment, notice: PaymentNotice) -> None:
        """
        Raises:
            ExternalPaymentMismatch: Our reference, the amount or the currency differ from the payment's (alerted)
        """
        problem: str | None = None
        if notice.reference is not None and notice.reference != payment.uuid:
            problem = f"reference {notice.reference}"
        elif (not math.isclose(notice.amount, payment.amount, abs_tol=SAME_AMOUNT)
              or notice.currency.upper() != payment.currency.upper()):
            problem = f"amount {notice.amount} {notice.currency}"
        if problem is None:
            return
        await alert(logger, "EXTERNAL_PAYMENT_MISMATCH", "a callback does not match the payment; nothing changed",
                    method=payment.method_id, payment=payment.uuid, external_id=payment.external_id,
                    expected=f"{payment.amount} {payment.currency}", reported=problem)
        raise ExternalPaymentMismatch()

    @staticmethod
    async def pending(payment: ExternalPayment, notice: PaymentNotice) -> None:
        """Nothing is decided yet: the payment stays as it is."""
        logger.info("external payment %s: pending reported while %s, kept", payment.uuid, payment.status.value)

    async def paid(self, payment: ExternalPayment, notice: PaymentNotice) -> None:
        if not payment.is_granted:
            await self.grant(payment)
        if payment.status in PAID_FROM:
            payment.status = ExternalPaymentStatus.PAID
            await payments.write(payment, "status")

    @staticmethod
    async def not_paid(payment: ExternalPayment, notice: PaymentNotice) -> None:
        if payment.status != ExternalPaymentStatus.PENDING:
            # Late or repeated: a payment reported paid stays so.
            logger.info("external payment %s: not paid reported while %s, kept", payment.uuid, payment.status.value)
            return
        payment.status = ExternalPaymentStatus.FAILED
        await payments.write(payment, "status")

    async def partially_refunded(self, payment: ExternalPayment, notice: PaymentNotice) -> None:
        """The rest stays credited, so does the access; an operator is told of each new refund."""
        if not payment.is_granted:
            await self.grant(payment)
        refunded: float = max(payment.refunded_amount, notice.refunded_amount or 0.0)
        news: bool = payment.status != ExternalPaymentStatus.PARTIALLY_REFUNDED or refunded > payment.refunded_amount
        payment.status = ExternalPaymentStatus.PARTIALLY_REFUNDED
        payment.refunded_amount = refunded
        await payments.write(payment, "status", "refunded_amount")
        if news:
            await alert(logger, "EXTERNAL_PAYMENT_PARTIALLY_REFUNDED", "part of a payment went back; the access stays",
                        method=payment.method_id, payment=payment.uuid, user_id=payment.user_id,
                        refunded=f"{refunded} of {payment.amount} {payment.currency}")

    async def disputed(self, payment: ExternalPayment, notice: PaymentNotice) -> None:
        """Under review the money is held, not returned: the access stays until a refund ends it."""
        if not payment.is_granted:
            await self.grant(payment)
        if payment.status == ExternalPaymentStatus.DISPUTED:
            return
        payment.status = ExternalPaymentStatus.DISPUTED
        await payments.write(payment, "status")
        await alert(logger, "EXTERNAL_PAYMENT_DISPUTED", "a payment is under the provider's review; the access stays",
                    method=payment.method_id, payment=payment.uuid, user_id=payment.user_id,
                    amount=f"{payment.amount} {payment.currency}")

    async def refunded(self, payment: ExternalPayment, notice: PaymentNotice) -> None:
        """All the money went back: the refund goes to Adapty on the period's own transaction, whose webhook ends it."""
        if payment.is_granted:
            await self.register(payment, refunded_at=datetime.now(UTC))
        payment.status = ExternalPaymentStatus.REFUNDED
        payment.refunded_amount = payment.amount
        await payments.write(payment, "status", "refunded_amount")
        await alert(logger, "EXTERNAL_PAYMENT_REFUNDED", "a payment went back in full; its access is taken back",
                    method=payment.method_id, payment=payment.uuid, user_id=payment.user_id,
                    amount=f"{payment.amount} {payment.currency}", was_granted=payment.is_granted)

    async def grant(self, payment: ExternalPayment) -> None:
        """Register the period the payment pays in Adapty, from now; the same transaction again is the same period."""
        payment.paid_at = payment.paid_at or datetime.now(UTC)
        result: SetTransactionResponse = await self.register(payment)
        product: CatalogEntry = self.product(payment)
        terms: SubscriptionTerms | None = period_terms(payment, product, as_utc(payment.paid_at))
        payment.granted_at = datetime.now(UTC)
        payment.adapty_transaction_id = adapty_transaction_id(payment.external_id)
        payment.access_until = (access_level_expiry(result, store_product_id=product.custom_store_product_id)
                                or (terms.expires_at if terms else None))
        await payments.write(payment, "paid_at", "granted_at", "adapty_transaction_id", "access_until")
        await get_herald().send_server_event(
            f"payment method {payment.method_id}: registered in Adapty\n"
            f"product: {payment.product_id}, {payment.amount} {payment.currency}\n{payment.user_id}"
        )

    async def register(self, payment: ExternalPayment, refunded_at: datetime | None = None) -> SetTransactionResponse:
        """
        Send the payment's period (with ``refunded_at``: its refund) to Adapty.

        Raises:
            ExternalPaymentNotRegistered: Adapty did not take it (alerted)
        """
        product: CatalogEntry = self.product(payment)
        method: PaymentMethod = self.method(payment)
        paid_at: datetime = as_utc(payment.paid_at)
        client = adapty_client()
        try:
            return await register_external_purchase(
                client,
                store=method.adapty_store,
                user_id=payment.user_id,
                store_product_id=product.custom_store_product_id,
                store_transaction_id=payment.external_id,
                price_value=payment.amount,
                price_currency=payment.currency,
                purchased_at=paid_at,
                refunded_at=refunded_at,
                subscription=period_terms(payment, product, paid_at),
            )
        except Exception as e:  # noqa
            await alert(logger, "EXTERNAL_PAYMENT_NOT_REGISTERED",
                        "Adapty did not take a payment's " + ("refund" if refunded_at else "period")
                        + "; the provider repeats the callback", method=payment.method_id, payment=payment.uuid,
                        error=type(e).__name__)
            raise ExternalPaymentNotRegistered()
        finally:
            await client.close()

    @staticmethod
    def product(payment: ExternalPayment) -> CatalogEntry:
        """
        The product the payment bought, even if it is no longer sold with the method.

        Raises:
            ExternalPaymentNotRegistered: The product is gone from the catalogue
        """
        product: CatalogEntry | None = InstalledConfig.catalog().get_by_config_product_id(payment.product_id)
        if product is None:
            raise ExternalPaymentNotRegistered(message="The payment's product is not in the catalogue")
        return product

    @staticmethod
    def method(payment: ExternalPayment) -> PaymentMethod:
        """
        The payment's method, whose custom store in Adapty registers its period.

        Raises:
            ExternalPaymentNotRegistered: The method is gone from the catalogue
        """
        method: PaymentMethod | None = InstalledConfig.catalog().get_payment_method(payment.method_id)
        if method is None:
            raise ExternalPaymentNotRegistered(message="The payment's method is not in the catalogue")
        return method
