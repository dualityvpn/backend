"""The ``telegram_stars_payments`` collection: a charge is inserted once, then each transition writes its own fields."""
from datetime import datetime
from uuid import UUID

from pymongo.errors import DuplicateKeyError

from model.account import UserAccount
from model.account.account import ProfileTier
from duality_config.catalog import InstalledConfig
from model.payments.telegram_stars import ADAPTY_SUBSCRIPTION, StarsPaymentStatus, TelegramStarsPayment
from sdk.repository.mongo.query_builder import AndQueryUnit, QueryBuilder
from usecases.api.subscription.adapty_purchase import tier_ends_with
from usecases.storage.shortcuts import get_telegram_stars_payment_storage


def by_charge(charge_id: str) -> AndQueryUnit:
    spec = AndQueryUnit()
    spec.add(QueryBuilder({"telegram_payment_charge_id": charge_id}))
    return spec


async def find_payment(charge_id: str) -> TelegramStarsPayment | None:
    return await get_telegram_stars_payment_storage().get_single(spec=by_charge(charge_id))


async def find_by_adapty_transaction(transaction_id: str) -> TelegramStarsPayment | None:
    spec = AndQueryUnit()
    spec.add(QueryBuilder({"adapty_transaction_id": transaction_id}))
    return await get_telegram_stars_payment_storage().get_single(spec=spec)


async def insert_once(payment: TelegramStarsPayment) -> TelegramStarsPayment:
    """
    Insert ``payment`` unless a record of its charge id exists; return the stored
    record. ``$setOnInsert`` with upsert: two concurrent first reports end up
    with one record (the unique index decides a tie).
    """
    try:
        await get_telegram_stars_payment_storage().update(
            item=payment, spec=by_charge(payment.telegram_payment_charge_id), upsert=True,
            custom_update_set={"$setOnInsert": payment.serialize()},
        )
    except DuplicateKeyError:
        # A concurrent first report won the unique index: its record is the one.
        pass
    return await find_payment(payment.telegram_payment_charge_id)


async def write(payment: TelegramStarsPayment, *fields: str) -> None:
    """Store ``fields`` of ``payment`` as they are on it (``$set``), nothing else."""
    stored: dict = payment.serialize()
    await get_telegram_stars_payment_storage().update(
        item=payment, spec=by_charge(payment.telegram_payment_charge_id), upsert=False,
        custom_update_set={"$set": {field: stored[field] for field in fields}},
    )


async def attach(payment: TelegramStarsPayment, user_id: UUID) -> None:
    """A charge recorded before its payer had an account now has one."""
    payment.user_id = user_id
    await write(payment, "user_id")


async def mark_rejected(payment: TelegramStarsPayment, reason: str) -> None:
    payment.status = StarsPaymentStatus.REJECTED
    payment.reject_reason = reason
    await write(payment, "status", "reject_reason", "user_id")


async def mark_applied(payment: TelegramStarsPayment, transaction_id: str, confirmed: bool, now: datetime) -> None:
    """Registered in Adapty (the period it pays set on it, see ``mark_subscription``)."""
    payment.status = StarsPaymentStatus.APPLIED
    payment.reject_reason = None
    payment.adapty_transaction_id = transaction_id
    payment.access_confirmed = confirmed
    payment.applied_at = now
    payment.adapty_refused = None
    await write(payment, "status", "reject_reason", "user_id", "adapty_transaction_id", "access_confirmed",
                "applied_at", "adapty_refused")


async def mark_subscription(payment: TelegramStarsPayment) -> None:
    """Store how the charge is registered in Adapty: the subscription period it pays (as set on it)."""
    await write(payment, "original_charge_id", "originally_purchased_at", "adapty_purchase_type", "access_until",
                "renews")


async def mark_renews(payment: TelegramStarsPayment, renews: bool) -> None:
    payment.renews = renews
    await write(payment, "renews")


ANY_STATUS = tuple(StarsPaymentStatus)


def subscription_spec(
        telegram_id: int, invoice_payload: str | None, statuses: tuple[StarsPaymentStatus, ...],
) -> AndQueryUnit:
    spec = AndQueryUnit()
    spec.add(QueryBuilder({"telegram_id": telegram_id}))
    spec.add(QueryBuilder({"invoice_payload": invoice_payload}))
    spec.add(QueryBuilder({"status": {"$in": [status.value for status in statuses]}}))
    return spec


async def subscription_charges(
        telegram_id: int, invoice_payload: str | None,
        statuses: tuple[StarsPaymentStatus, ...] = (StarsPaymentStatus.APPLIED,),
        excluding: str | None = None,
) -> list[TelegramStarsPayment]:
    """Charges of one Telegram subscription (one payer, one invoice payload) in ``statuses``, oldest first."""
    spec: AndQueryUnit = subscription_spec(telegram_id, invoice_payload, statuses)
    if excluding is not None:
        spec.add(QueryBuilder({"telegram_payment_charge_id": {"$ne": excluding}}))
    return await get_telegram_stars_payment_storage().list(spec=spec, sort=[("created_ts", 1)])


async def registered_periods(telegram_id: int, invoice_payload: str | None) -> list[TelegramStarsPayment]:
    """The applied charges of one Telegram subscription registered as subscription periods of an account."""
    spec: AndQueryUnit = subscription_spec(telegram_id, invoice_payload, (StarsPaymentStatus.APPLIED,))
    spec.add(QueryBuilder({"adapty_purchase_type": ADAPTY_SUBSCRIPTION}))
    spec.add(QueryBuilder({"access_until": {"$ne": None}}))
    spec.add(QueryBuilder({"user_id": {"$ne": None}}))
    return await get_telegram_stars_payment_storage().list(spec=spec)


async def mark_adapty_refused(payment: TelegramStarsPayment, reason: str) -> None:
    payment.adapty_refused = reason
    await write(payment, "adapty_refused")


async def mark_closed(payment: TelegramStarsPayment, status: StarsPaymentStatus) -> None:
    """REFUNDED or VOID."""
    payment.status = status
    await write(payment, "status")


async def mark_alerted(payment: TelegramStarsPayment) -> None:
    payment.pending_alerted = True
    await write(payment, "pending_alerted")


async def applied_payments(user_id: UUID) -> list[TelegramStarsPayment]:
    spec = AndQueryUnit()
    spec.add(QueryBuilder({"user_id": str(user_id)}))
    spec.add(QueryBuilder({"status": StarsPaymentStatus.APPLIED.value}))
    return await get_telegram_stars_payment_storage().list(spec=spec)


# Adapty's refusal of a grace period sent without a billing issue (grace_period_billing_error):
# our own mistake, fixed, so such a charge goes back to the sweep.
GRACE_PERIOD_REFUSAL = "grace_period_expires_at is specified"


async def release_grace_period_refusals() -> None:
    """Charges Adapty refused for a grace period without a billing issue: back to the sweep."""
    spec = AndQueryUnit()
    spec.add(QueryBuilder({"status": StarsPaymentStatus.PENDING.value}))
    spec.add(QueryBuilder({"adapty_refused": {"$regex": GRACE_PERIOD_REFUSAL}}))
    await get_telegram_stars_payment_storage().update_custom(
        spec=spec, custom_update_set={"$set": {"adapty_refused": None}},
    )


async def pending_since(moment: datetime) -> list[TelegramStarsPayment]:
    """Every charge PENDING since before ``moment``, but those Adapty refused (they wait for a person)."""
    spec = AndQueryUnit()
    spec.add(QueryBuilder({"status": StarsPaymentStatus.PENDING.value}))
    spec.add(QueryBuilder({"created_ts": {"$lt": int(moment.timestamp())}}))
    spec.add(QueryBuilder({"adapty_refused": None}))
    return await get_telegram_stars_payment_storage().list(spec=spec)


async def stars_subscription_of(user: UserAccount) -> TelegramStarsPayment | None:
    """The Stars charge whose period the account's tier is (same level, same end); None when it comes from elsewhere."""
    if user.tier.active_until is None or user.tier.tier != ProfileTier.SUBSCRIPTION:
        return None
    for charge in await applied_payments(user.uuid):
        if charge_wrote_tier(user, charge):
            return charge
    return None


def charge_wrote_tier(user: UserAccount, charge: TelegramStarsPayment) -> bool:
    """The account's tier is this charge's period: same level, ending with it (or with it plus our renewal grace)."""
    if user.tier.active_until is None or user.tier.tier != ProfileTier.SUBSCRIPTION:
        return False
    product = InstalledConfig.catalog().get_by_config_product_id(charge.product_id)
    if not product or product.access_level != user.tier.access_level_id:
        return False
    return tier_ends_with(user.tier.active_until, charge.access_until)


OPEN_STATUSES = (StarsPaymentStatus.PENDING, StarsPaymentStatus.APPLIED)


async def recurring_charges_of(telegram_id: int | None, user_id: UUID) -> list[TelegramStarsPayment]:
    """The PENDING or APPLIED subscription payments of a Telegram user or of an account."""
    found: dict[str, TelegramStarsPayment] = {}
    for charge in await open_recurring({"user_id": str(user_id)}):
        found[charge.telegram_payment_charge_id] = charge
    if telegram_id is not None:
        for charge in await open_recurring({"telegram_id": telegram_id}):
            found[charge.telegram_payment_charge_id] = charge
    return list(found.values())


async def open_recurring(owner: dict) -> list[TelegramStarsPayment]:
    spec = AndQueryUnit()
    spec.add(QueryBuilder(owner))
    spec.add(QueryBuilder({"is_recurring": True}))
    spec.add(QueryBuilder({"status": {"$in": [status.value for status in OPEN_STATUSES]}}))
    return await get_telegram_stars_payment_storage().list(spec=spec)


async def charges_of_invoice(invoice_payload: str) -> list[TelegramStarsPayment]:
    """Every charge recorded for one invoice payload, whatever its status."""
    spec = AndQueryUnit()
    spec.add(QueryBuilder({"invoice_payload": invoice_payload}))
    return await get_telegram_stars_payment_storage().list(spec=spec)
