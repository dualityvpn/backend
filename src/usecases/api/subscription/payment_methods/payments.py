"""The ``external_payments`` collection: a payment is created at its checkout, then each callback writes it."""
from datetime import UTC, datetime

from model.payments.external import ExternalPayment
from sdk.repository.mongo.query_builder import AndQueryUnit, QueryBuilder
from usecases.storage.shortcuts import get_external_payment_storage


def by_external_id(method_id: str, external_id: str) -> AndQueryUnit:
    spec = AndQueryUnit()
    spec.add(QueryBuilder({"external_id": external_id, "method_id": method_id}))
    return spec


async def create(payment: ExternalPayment) -> None:
    await get_external_payment_storage().create(payment)


async def find(method_id: str, external_id: str) -> ExternalPayment | None:
    return await get_external_payment_storage().get_single(spec=by_external_id(method_id, external_id))


async def find_by_adapty_transaction(transaction_id: str) -> ExternalPayment | None:
    """The payment registered in Adapty under ``transaction_id``, whatever the method."""
    spec = AndQueryUnit()
    spec.add(QueryBuilder({"adapty_transaction_id": transaction_id}))
    return await get_external_payment_storage().get_single(spec=spec)


async def write(payment: ExternalPayment, *fields: str) -> None:
    """Store ``fields`` of ``payment`` as they are on it, and the time of the change (``$set``), nothing else."""
    payment.updated_at = datetime.now(UTC)
    stored: dict = payment.serialize()
    await get_external_payment_storage().update(
        item=payment, spec=by_external_id(payment.method_id, payment.external_id), upsert=False,
        custom_update_set={"$set": {field: stored[field] for field in (*fields, "updated_at")}},
    )
