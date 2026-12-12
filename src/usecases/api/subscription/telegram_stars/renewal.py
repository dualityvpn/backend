"""A Stars subscription's renewal changed in Telegram or from our side: Adapty gets the new renew status."""
import logging
from datetime import UTC, datetime
from enum import StrEnum
from typing import Self
from uuid import UUID

from pydantic import Field

from adapters.telegram.alert import alert
from adapters.telegram.customer_bot import TelegramCustomerBotClient
from model.payments.telegram_stars import TelegramStarsPayment
from sdk.datetimes import as_utc
from sdk.usecase import BaseUseCaseRequest
from sdk.usecase.response import BaseUseCaseResponseData
from sdk.usecase.use_case import BaseUseCase, BaseUseCaseResponse
from settings import Settings

from . import payments
from .registration import charge_lock, charge_terms, register_charge, registered_product

logger = logging.getLogger(__name__)


class RenewalState(StrEnum):
    """``BotSubscriptionUpdated.state``."""
    CANCELED = "canceled"
    ACTIVE = "active"
    FAILED = "failed"


class UpdateStarsRenewalRequest(BaseUseCaseRequest):
    telegram_id: int = Field(gt=0)
    invoice_payload: str
    state: RenewalState


class UpdateStarsRenewalResponse(BaseUseCaseResponseData):
    found: bool = Field(description="A registered subscription period of this payer and invoice was found")
    renews: bool | None = None


class UpdateStarsRenewalUseCase(BaseUseCase):

    async def __execute__(
        self: Self,
        request: UpdateStarsRenewalRequest,
    ) -> BaseUseCaseResponse[UpdateStarsRenewalResponse]:
        current: TelegramStarsPayment | None = await current_period(request.telegram_id, request.invoice_payload)
        if current is None:
            self.logger.warning("stars: renewal state %s for a subscription not on file", request.state)
            return BaseUseCaseResponse(UpdateStarsRenewalResponse(found=False))
        renews: bool = request.state == RenewalState.ACTIVE
        await send_renew_status(current, renews, failed=request.state == RenewalState.FAILED)
        return BaseUseCaseResponse(UpdateStarsRenewalResponse(found=True, renews=renews))


async def current_period(telegram_id: int, invoice_payload: str | None) -> TelegramStarsPayment | None:
    """The registered period of this subscription that ends last."""
    periods: list[TelegramStarsPayment] = await payments.registered_periods(telegram_id, invoice_payload)
    return max(periods, key=lambda charge: as_utc(charge.access_until), default=None)


async def send_renew_status(current: TelegramStarsPayment, renews: bool, failed: bool = False) -> None:
    """
    Send the current period again (the same transaction id: an update, not a renewal) with a new renew status.

    Raises:
        ApplicationError: If the product is gone from the catalog, or Adapty failed
    """
    product = registered_product(current)
    now: datetime = datetime.now(UTC)
    async with charge_lock(current.telegram_payment_charge_id) as _lock:
        assert await _lock.owned()
        terms = charge_terms(current, renews, renew_status_changed_at=now,
                             billing_issue_detected_at=now if failed else None)
        await register_charge(current, product, terms)
        await payments.mark_renews(current, renews)


async def cancel_in_telegram(telegram_id: int, charge_ids: list[str], reason: str) -> Exception | None:
    """
    Cancel the renewal with ``editUserStarSubscription``, trying the charge ids in order.

    Returns:
        None when Telegram accepted one; the last error otherwise
    """
    client = TelegramCustomerBotClient(bot_token=Settings.TELEGRAM_CUSTOMER_BOT_TOKEN)
    error: Exception | None = None
    try:
        for charge_id in charge_ids:
            try:
                await client.edit_user_star_subscription(telegram_id, charge_id, is_canceled=True)
            except Exception as e:  # noqa
                error = e
                logger.warning("stars: editUserStarSubscription refused charge id %s: %s", charge_id, type(e).__name__)
                continue
            logger.warning("stars: renewal cancelled in Telegram with charge id %s: reason=%s", charge_id, reason)
            return None
    finally:
        await client.close()
    return error


async def stop_renewal(telegram_id: int, invoice_payload: str | None, reason: str) -> None:
    """
    End a Stars subscription's renewal from our side, in Telegram and in Adapty.

    Best-effort: never raises; a step that fails is alerted (``STARS_RENEWAL_NOT_STOPPED``).
    """
    charges = await payments.subscription_charges(telegram_id, invoice_payload, statuses=payments.ANY_STATUS)
    recurring: list[TelegramStarsPayment] = [charge for charge in charges if charge.is_recurring]
    if not recurring:
        return
    latest: TelegramStarsPayment = recurring[-1]
    # Telegram does not say which charge id it wants: the subscription's first payment, then the latest.
    first_id: str = latest.original_charge_id or recurring[0].telegram_payment_charge_id
    charge_ids: list[str] = [first_id]
    if latest.telegram_payment_charge_id != first_id:
        charge_ids.append(latest.telegram_payment_charge_id)
    error: Exception | None = await cancel_in_telegram(telegram_id, charge_ids, reason)
    if error is not None:
        await alert(logger, "STARS_RENEWAL_NOT_STOPPED", f"telegram stars: Telegram did not cancel the renewal "
                    f"({type(error).__name__}); cancel it by hand", reason=reason,
                    charge=latest.telegram_payment_charge_id)
    try:
        current = await current_period(telegram_id, invoice_payload)
        if current is not None and current.renews:
            await send_renew_status(current, renews=False)
    except Exception as e:  # noqa
        await alert(logger, "STARS_RENEWAL_NOT_STOPPED", f"telegram stars: Adapty still expects a renewal "
                    f"({type(e).__name__})", reason=reason, charge=latest.telegram_payment_charge_id)


async def stop_renewals_of(user_id: UUID, telegram_id: int | None, reason: str) -> None:
    """Every renewing Stars subscription of an account (account deletion). Never raises."""
    if not telegram_id:
        return
    try:
        renewing = {charge.invoice_payload for charge in await payments.applied_payments(user_id) if charge.renews}
    except Exception as e:  # noqa
        await alert(logger, "STARS_RENEWAL_NOT_STOPPED", f"telegram stars: subscriptions not read "
                    f"({type(e).__name__})", reason=reason, account=user_id)
        return
    for invoice_payload in renewing:
        await stop_renewal(telegram_id, invoice_payload, reason)
