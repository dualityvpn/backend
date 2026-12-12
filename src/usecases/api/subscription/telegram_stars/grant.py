"""Granting a paid Stars charge: record it, then register it in Adapty (now, or from the sweep)."""
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import NamedTuple, Self
from uuid import UUID

from adapters.adapty.models import SetTransactionResponse
from adapters.telegram import get_herald
from adapters.telegram.alert import alert
from model.account import UserAccount
from duality_config.catalog import CatalogEntry
from model.payments.telegram_stars import ADAPTY_SUBSCRIPTION, StarsPaymentStatus, TelegramStarsPayment
from sdk.datetimes import as_utc
from sdk.usecase import ApplicationError
from sdk.usecase.use_case import BaseUseCaseResponse
from usecases.api.auth.telegram_auth.base import BaseTelegramAuthUseCase
from usecases.api.subscription.adapty_purchase import access_level_expiry, adapty_transaction_id
from usecases.api.telegram_bot.notices import notify_payment_result

from . import payments
from .exceptions import GrantRefused, NoAccountYet, PurchaseRefusal
from .models import GrantStarsPaymentRequest, GrantStarsPaymentResponse, StarsPurchase
from .payload import InvoicePayload
from .purchase import BaseStarsUseCase, period_days
from .refund import refund_undeliverable
from .registration import CHARGE_LOCK_WAIT, charge_lock, charge_price_usd, charge_terms, register_charge
from .renewal import stop_renewal

# How long a paid charge may wait for its lock while Telegram waits for the
# webhook's answer. Whatever cannot be registered now is registered by the sweep.
GRANT_LOCK_WAIT = 5
# The sweep leaves a charge this long to the webhook's own attempt.
SWEEP_AFTER = timedelta(minutes=2)
# A charge pending this long is alerted (once).
PENDING_ALERT_AFTER = timedelta(minutes=15)
# A payer who still has no account this long after paying: REJECTED, no_account.
NO_ACCOUNT_GIVE_UP = timedelta(hours=1)

CLOSED = (StarsPaymentStatus.REFUNDED, StarsPaymentStatus.VOID)


class Settled(NamedTuple):
    payment: TelegramStarsPayment
    registered_now: bool


class SubscriptionPeriod(NamedTuple):
    original_charge_id: str
    originally_purchased_at: datetime
    access_until: datetime


@dataclass(frozen=True)
class ChargeData:
    """What a report of a charge says about it; one charge id always says the same."""
    amount_stars: int
    currency: str
    product_id: str
    telegram_id: int
    invoice_payload: str | None


def is_configuration_error(error: Exception) -> bool:
    """Adapty refused the transaction itself (a product or store not set up): repeating will not help."""
    if not isinstance(error, ApplicationError) or error.error_source != "adapty":
        return False
    status: int = error.status or 0
    return 400 <= status < 500 and status not in (408, 429)


def is_our_refusal(error: Exception) -> bool:
    """A refusal of ours below 500: final, not left to the sweep."""
    if not isinstance(error, ApplicationError) or error.error_source == "adapty":
        return False
    return (error.status or 500) < 500


def is_finally_rejected(payment: TelegramStarsPayment) -> bool:
    """REJECTED for good; a charge rejected only for want of an account may still be granted."""
    return payment.status == StarsPaymentStatus.REJECTED and payment.reject_reason != PurchaseRefusal.NO_ACCOUNT.value


def period_end(payment: TelegramStarsPayment, product: CatalogEntry) -> datetime:
    """Telegram's subscription_expiration_date, else one period after the payment."""
    if payment.subscription_expires_at:
        return as_utc(payment.subscription_expires_at)
    return as_utc(payment.created_at) + timedelta(days=period_days(product))


class GrantStarsPaymentUseCase(BaseStarsUseCase):
    """Record a Stars charge and register it in Adapty; idempotent on the charge id (409 refused, 503 report again)."""

    async def __execute__(
        self: Self,
        request: GrantStarsPaymentRequest,
    ) -> BaseUseCaseResponse[GrantStarsPaymentResponse]:
        try:
            user: UserAccount | None = await BaseTelegramAuthUseCase.find_user_by_telegram_id(request.telegram_id)
            payment: TelegramStarsPayment = await self.record(request, user)
        except GrantRefused:
            raise
        except Exception as e:  # noqa
            # Not recorded: the only case in which the charge must be reported again.
            await alert(self.logger, "STARS_CHARGE_NOT_RECORDED", f"report it again ({type(e).__name__})",
                        charge=request.telegram_payment_charge_id)
            raise ApplicationError(status=503, message="Charge not recorded, report it again")

        if payment.status == StarsPaymentStatus.APPLIED:
            return self.response(payment, user, already_processed=True)
        if payment.status in CLOSED:
            raise GrantRefused(PurchaseRefusal.CHARGE_CLOSED, payment)
        if is_finally_rejected(payment):
            raise GrantRefused(PurchaseRefusal(payment.reject_reason), payment)
        try:
            settled: Settled = await self.settle(payment, lock_wait=GRANT_LOCK_WAIT)
        except GrantRefused:
            raise
        except Exception as e:  # noqa
            if is_our_refusal(e):
                raise
            self.logger.warning("stars: charge recorded, not registered yet (%s), left to the sweep: charge=%s",
                                type(e).__name__, payment.telegram_payment_charge_id)
            return self.response(await self.read_again(payment), user, already_processed=False)
        return self.response(settled.payment, user, already_processed=not settled.registered_now)

    async def read_again(self, payment: TelegramStarsPayment) -> TelegramStarsPayment:
        """The charge as stored now; the copy at hand when it cannot be read."""
        try:
            return await payments.find_payment(payment.telegram_payment_charge_id) or payment
        except Exception as e:  # noqa
            self.logger.warning("stars: charge %s not read again (%s)", payment.telegram_payment_charge_id,
                                type(e).__name__)
            return payment

    async def record(self, request: GrantStarsPaymentRequest, user: UserAccount | None) -> TelegramStarsPayment:
        """
        The charge on file: inserted if new, else read and checked against the request.

        Raises:
            GrantRefused: ``charge_mismatch`` for a known charge reported with other data
        """
        fresh: TelegramStarsPayment = self.new_payment(request, user)
        stored: TelegramStarsPayment = await payments.insert_once(fresh)
        if stored.uuid == fresh.uuid:
            return stored
        await self.check_same_charge(stored, request)
        if user is None or stored.user_id is not None:
            return stored
        if stored.status == StarsPaymentStatus.PENDING:
            await payments.attach(stored, user.uuid)
        return stored

    async def settle(self, payment: TelegramStarsPayment, lock_wait: float = CHARGE_LOCK_WAIT) -> Settled:
        """
        Check a recorded charge and register it in Adapty, under the charge's lock.

        Raises:
            GrantRefused: When the charge cannot be granted (it is stored REJECTED first)
            NoAccountYet: When the payer has no active account
            Exception: Anything transient (Adapty, Redis, MongoDB); the charge stays PENDING
        """
        async with charge_lock(payment.telegram_payment_charge_id, wait=lock_wait) as _lock:
            assert await _lock.owned()
            payment = await payments.find_payment(payment.telegram_payment_charge_id)
            if payment.status == StarsPaymentStatus.APPLIED:
                return Settled(payment, registered_now=False)
            if payment.status in CLOSED:
                raise GrantRefused(PurchaseRefusal.CHARGE_CLOSED, payment)
            user: UserAccount | None = await BaseTelegramAuthUseCase.find_user_by_telegram_id(payment.telegram_id)
            if not user:
                raise NoAccountYet()
            await self._check(payment, user)
            product: CatalogEntry = await self._register(payment)

        await get_herald().send_server_event(
            f"telegram stars: registered in Adapty\n"
            f"product: {product.custom_store_product_id}, stars: {payment.amount_stars}, "
            f"usd: {charge_price_usd(payment, product)}\n{user.uuid}"
        )
        return Settled(payment, registered_now=True)

    async def _check(self, payment: TelegramStarsPayment, user: UserAccount) -> None:
        """
        Decide from the record whether the charge may be granted to ``user``.

        Raises:
            GrantRefused: When it may not (the charge is stored REJECTED first)
        """
        if payment.user_id is not None and not await self.is_payer_account(payment.user_id, user):
            await self.reject(payment, PurchaseRefusal.OTHER_ACCOUNT)
        payment.user_id = user.uuid
        refusal: PurchaseRefusal | None = await self.charge_refusal(payment, user)
        if refusal:
            await self.reject(payment, refusal)

    async def charge_refusal(self, payment: TelegramStarsPayment, user: UserAccount) -> PurchaseRefusal | None:
        """What is wrong with a recorded charge; an invoice made for the payer's own former account is theirs too."""
        purchase = StarsPurchase(
            telegram_id=payment.telegram_id,
            invoice_payload=payment.invoice_payload or "",
            total_amount=payment.amount_stars,
            currency=payment.currency,
        )
        refusal: PurchaseRefusal | None = self.offer_refusal(purchase)
        if refusal:
            return refusal
        invoice: InvoicePayload | None = InvoicePayload.parse(payment.invoice_payload)
        if invoice and not await self.is_payer_account(invoice.user_id, user):
            return PurchaseRefusal.PAYLOAD_MISMATCH
        return None

    async def _register(self, payment: TelegramStarsPayment) -> CatalogEntry:
        """Register the charge in Adapty as the subscription period it pays, and store it APPLIED."""
        product: CatalogEntry = self.find_product(payment.product_id)
        period: SubscriptionPeriod = await self.subscription_period(payment, product)
        payment.original_charge_id = period.original_charge_id
        payment.originally_purchased_at = period.originally_purchased_at
        payment.access_until = period.access_until
        payment.adapty_purchase_type = ADAPTY_SUBSCRIPTION
        payment.renews = payment.is_recurring
        try:
            result: SetTransactionResponse = await register_charge(
                payment, product, charge_terms(payment, renews=payment.is_recurring),
            )
        except Exception as e:  # noqa
            if is_configuration_error(e) and not payment.adapty_refused:
                await self.report_adapty_refusal(payment, product, e)
            raise
        await payments.mark_subscription(payment)
        confirmed: bool = access_level_expiry(result, access_level_id=product.access_level) is not None
        await payments.mark_applied(payment, adapty_transaction_id(payment.telegram_payment_charge_id), confirmed,
                                    datetime.now(UTC))
        return product

    async def report_adapty_refusal(self, payment: TelegramStarsPayment, product: CatalogEntry,
                                    error: ApplicationError) -> None:
        await payments.mark_adapty_refused(payment, f"{error.status}: {str(error.message)[:200]}")
        await alert(
            self.logger, "STARS_ADAPTY_REFUSED",
            "telegram stars: Adapty REFUSED the transaction (check the telegram_stars store and "
            "its products in Adapty); the charge waits, not retried",
            charge=payment.telegram_payment_charge_id, status=error.status,
            product=product.custom_store_product_id, account=payment.user_id,
        )

    async def subscription_period(self, payment: TelegramStarsPayment, product: CatalogEntry) -> SubscriptionPeriod:
        """The period this charge pays: a renewal continues the subscription its invoice payload names."""
        own = SubscriptionPeriod(payment.telegram_payment_charge_id, as_utc(payment.created_at),
                                 period_end(payment, product))
        is_renewal: bool = payment.is_recurring and not payment.is_first_recurring
        if not is_renewal:
            return own
        earlier: list[TelegramStarsPayment] = await payments.subscription_charges(
            payment.telegram_id, payment.invoice_payload, excluding=payment.telegram_payment_charge_id,
        )
        if not earlier:
            self.logger.warning("stars: renewal without its first payment on file, registered as a new "
                                "subscription: charge=%s", payment.telegram_payment_charge_id)
            return own
        previous: TelegramStarsPayment = earlier[-1]
        return SubscriptionPeriod(
            original_charge_id=previous.original_charge_id or previous.telegram_payment_charge_id,
            originally_purchased_at=as_utc(previous.originally_purchased_at or previous.created_at),
            access_until=own.access_until,
        )

    @classmethod
    async def is_payer_account(cls, account_id: UUID, payer: UserAccount) -> bool:
        """The payer's current account, or one of their own deactivated accounts (same Telegram id)."""
        if account_id == payer.uuid:
            return True
        former: UserAccount | None = await BaseTelegramAuthUseCase.find_user_by_uuid(account_id)
        return bool(former and not former.is_active and former.telegram_id == payer.telegram_id)

    @classmethod
    async def settle_pending(cls, older_than: timedelta, now: datetime | None = None) -> dict[str, int]:
        """
        The sweep, run from the heartbeat: settle every charge PENDING longer than ``older_than``.

        Returns:
            How many charges ended in each outcome
        """
        now = now or datetime.now(UTC)
        counts: dict[str, int] = {}
        uc = cls()
        await payments.release_grace_period_refusals()
        for payment in await payments.pending_since(now - older_than):
            outcome: str = await uc.sweep_one(payment, now)
            counts[outcome] = counts.get(outcome, 0) + 1
        return counts

    async def sweep_one(self, payment: TelegramStarsPayment, now: datetime) -> str:
        age: timedelta = now - as_utc(payment.created_at)
        try:
            settled: Settled = await self.settle(payment)
            if settled.registered_now:
                payer = await BaseTelegramAuthUseCase.find_user_by_telegram_id(settled.payment.telegram_id)
                await notify_payment_result(payer, settled.payment)
            return "applied"
        except GrantRefused:
            return "rejected"
        except NoAccountYet:
            if await self.has_no_account_for_good(payment, age):
                await self.reject_without_account(payment)
                return "rejected"
            outcome = "no_account_yet"
        except Exception as e:  # noqa
            self.logger.warning("stars sweep: charge %s not settled (%s)", payment.telegram_payment_charge_id,
                                type(e).__name__)
            outcome = "still_pending"
        if age > PENDING_ALERT_AFTER and not payment.pending_alerted:
            await alert(
                self.logger, "STARS_CHARGE_STUCK_PENDING", f"telegram stars: PAID, STILL PENDING after {age}",
                charge=payment.telegram_payment_charge_id, account=payment.user_id,
            )
            await payments.mark_alerted(payment)
        return outcome

    @staticmethod
    async def has_no_account_for_good(payment: TelegramStarsPayment, age: timedelta) -> bool:
        """The payer deleted their account, or never made one within ``NO_ACCOUNT_GIVE_UP``."""
        if age > NO_ACCOUNT_GIVE_UP:
            return True
        return bool(await BaseTelegramAuthUseCase.find_deactivated_account(payment.telegram_id))

    async def reject_without_account(self, payment: TelegramStarsPayment) -> None:
        await self.reject(payment, PurchaseRefusal.NO_ACCOUNT, raises=False)
        if payment.status == StarsPaymentStatus.REFUNDED:
            return
        if payment.is_recurring:
            # A renewal nobody can receive: no further period is charged.
            await stop_renewal(payment.telegram_id, payment.invoice_payload, reason="no_account")

    @classmethod
    def new_payment(cls, request: GrantStarsPaymentRequest, user: UserAccount | None) -> TelegramStarsPayment:
        return TelegramStarsPayment(
            telegram_payment_charge_id=request.telegram_payment_charge_id,
            user_id=user.uuid if user else None,
            telegram_id=request.telegram_id,
            product_id=cls.sold_product_id(request) or "",
            invoice_payload=request.invoice_payload,
            amount_stars=request.total_amount,
            currency=request.currency,
            is_recurring=request.is_recurring,
            is_first_recurring=request.is_first_recurring,
            subscription_expires_at=request.subscription_expiration_date,
        )

    async def check_same_charge(self, payment: TelegramStarsPayment, request: GrantStarsPaymentRequest) -> None:
        """
        A report of a known charge with other data changes nothing and is alerted.

        Raises:
            GrantRefused: ``charge_mismatch``
        """
        reported = ChargeData(
            amount_stars=request.total_amount, currency=request.currency,
            product_id=self.sold_product_id(request) or "", telegram_id=request.telegram_id,
            invoice_payload=request.invoice_payload,
        )
        recorded = ChargeData(
            amount_stars=payment.amount_stars, currency=payment.currency, product_id=payment.product_id,
            telegram_id=payment.telegram_id, invoice_payload=payment.invoice_payload,
        )
        if reported == recorded:
            return
        await alert(
            self.logger, "STARS_CHARGE_MISMATCH",
            "telegram stars: CHARGE RE-REPORTED WITH OTHER DATA, nothing changed",
            charge=payment.telegram_payment_charge_id, recorded=recorded, reported=reported,
        )
        await refund_undeliverable(payment, PurchaseRefusal.CHARGE_MISMATCH)
        raise GrantRefused(PurchaseRefusal.CHARGE_MISMATCH, payment)

    async def reject(self, payment: TelegramStarsPayment, refusal: PurchaseRefusal, raises: bool = True) -> None:
        """
        Store the charge as paid but not granted and alert the people who can refund it.

        Raises:
            GrantRefused: Unless ``raises`` is False
        """
        await payments.mark_rejected(payment, refusal.value)
        await alert(
            self.logger, "STARS_CHARGE_REJECTED", f"telegram stars: PAID BUT NOT GRANTED ({refusal.value})",
            charge=payment.telegram_payment_charge_id, product=payment.product_id,
            stars=f"{payment.amount_stars} {payment.currency}",
            account=payment.user_id or "none",
        )
        await refund_undeliverable(payment, refusal)
        if raises:
            raise GrantRefused(refusal, payment)

    @staticmethod
    def response(
            payment: TelegramStarsPayment,
            user: UserAccount | None,
            already_processed: bool,
    ) -> BaseUseCaseResponse[GrantStarsPaymentResponse]:
        pending: bool = payment.status != StarsPaymentStatus.APPLIED
        return BaseUseCaseResponse(GrantStarsPaymentResponse(
            payment_id=payment.uuid,
            user_id=payment.user_id or (user.uuid if user else None),
            already_processed=already_processed,
            pending=pending,
            needs_review=pending and bool(payment.adapty_refused),
            access_until=payment.access_until if payment.access_confirmed else None,
        ))
