"""Taking a Stars charge back (REFUNDED or VOID): the refund is registered in Adapty on the same transaction."""
from datetime import UTC, datetime
from typing import Self

from pydantic import Field

from adapters.adapty.models import SubscriptionTerms
from adapters.telegram import get_herald
from model.account import UserAccount
from model.account.account import ProfileTier
from model.payments.telegram_stars import StarsPaymentStatus, TelegramStarsPayment
from sdk.usecase import ApplicationError, BaseUseCaseRequest
from sdk.usecase.response import BaseUseCaseResponseData
from sdk.usecase.use_case import BaseUseCaseResponse
from usecases.api.auth.base import BaseAuthUseCase
from usecases.api.subscription.adapty_v2.handlers.package_handler import PackageHandler
from usecases.api.subscription.adapty_v2.handlers.tier_handler import TierHandler
from usecases.api.subscription.adapty_v2.handlers.user_handler import UserHandler

from . import payments
from .purchase import BaseStarsUseCase
from .refund import refund_in_telegram
from .registration import charge_lock, charge_terms, register_charge, registered_product
from .renewal import stop_renewal


def refund_terms(payment: TelegramStarsPayment) -> SubscriptionTerms | None:
    """The period the charge was registered with, not renewing; None for a legacy one-time charge."""
    if not payment.is_subscription_period:
        return None
    return charge_terms(payment, renews=False)


async def end_tier_written_by(charge: TelegramStarsPayment) -> bool:
    """
    End the account's tier when it is this charge's period, so a refund or void does not depend on
    Adapty's webhook still matching it. A LIFETIME tier is left alone.

    Returns:
        True when the account is FREE now
    """
    if charge.user_id is None:
        return False
    user: UserAccount | None = await BaseAuthUseCase.find_user_by_uuid(charge.user_id)
    if user is None or not payments.charge_wrote_tier(user, charge):
        return False
    _, tier_after = await TierHandler.downgrade_user(user)
    if tier_after != ProfileTier.FREE:
        return False
    user.tier.access_level_id = None
    await UserHandler.persist_tier_fields(user, "access_level_id")
    await PackageHandler(user.uuid).reset_to_default()
    return True


class VoidStarsPaymentRequest(BaseUseCaseRequest):
    telegram_payment_charge_id: str = Field(min_length=1)
    refunded: bool = Field(default=True, description="True: REFUNDED (the money went back). False: VOID")
    refund_in_telegram: bool = Field(
        default=False, description="Return the Stars with refundStarPayment first (the admin refund)",
    )


class VoidStarsPaymentResponse(BaseUseCaseResponseData):
    status: str
    refunded_in_adapty: bool = Field(description="The purchase had been registered in Adapty and its refund now is")


class VoidStarsPaymentUseCase(BaseStarsUseCase):
    """Mark a charge REFUNDED / VOID, refunding it in Adapty when it was registered there; repeatable."""

    async def __execute__(
        self: Self,
        request: VoidStarsPaymentRequest,
    ) -> BaseUseCaseResponse[VoidStarsPaymentResponse]:
        status = StarsPaymentStatus.REFUNDED if request.refunded else StarsPaymentStatus.VOID
        async with charge_lock(request.telegram_payment_charge_id) as _lock:
            assert await _lock.owned()
            payment: TelegramStarsPayment | None = await payments.find_payment(request.telegram_payment_charge_id)
            if not payment:
                raise ApplicationError(status=404, message="No such charge")
            registered: bool = payment.adapty_transaction_id is not None
            if payment.status == StarsPaymentStatus.REFUNDED:
                # Already refunded (Telegram reports our own refunds too): nothing more to do.
                return BaseUseCaseResponse(VoidStarsPaymentResponse(status=payment.status.value,
                                                                    refunded_in_adapty=registered))
            if request.refund_in_telegram:
                await self.return_the_stars(payment)
            if registered:
                await register_charge(payment, registered_product(payment), refund_terms(payment),
                                      refunded_at=datetime.now(UTC))
            await payments.mark_closed(payment, status)
            await end_tier_written_by(payment)
        if payment.is_recurring:
            # A refunded or voided subscription is not charged again.
            await stop_renewal(payment.telegram_id, payment.invoice_payload, reason=status.value.lower())
        await get_herald().send_server_event(
            f"telegram stars: charge {status.value}\ncharge: {payment.telegram_payment_charge_id}\n"
            f"refund registered in Adapty: {'yes' if registered else 'no (never registered)'}\n{payment.user_id}"
        )
        return BaseUseCaseResponse(VoidStarsPaymentResponse(status=status.value, refunded_in_adapty=registered))

    @staticmethod
    async def return_the_stars(payment: TelegramStarsPayment) -> None:
        """
        Raises:
            ApplicationError: 502 when Telegram did not return the Stars (nothing else is changed)
        """
        if not await refund_in_telegram(payment):
            raise ApplicationError(status=502, message="Telegram did not return the Stars; nothing changed")
