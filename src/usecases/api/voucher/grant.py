"""
Giving the subscription of a redeemed voucher.

A voucher is a purchase made outside the app stores, so it goes to Adapty like a Telegram Stars
charge: ``register_custom_store_period`` as one non-renewing period of a subscription of the custom
store ``voucher`` (``Store.VOUCHER``), and Adapty's webhook writes the tier (``AdaptyVoucherGrant``).
The catalogue resolves a voucher event's product by its custom store id under that store.
"""
from datetime import datetime
from typing import Protocol
from uuid import UUID

from duality_config.catalog import CatalogEntry, InstalledConfig, Store, Voucher
from model.voucher import VoucherKey
from sdk.datetimes import add_months, as_utc
from usecases.api.subscription.adapty_purchase import CustomStorePeriod, register_custom_store_period

from .base import BaseVoucherUseCase


class VoucherGrant(Protocol):
    """Gives the account that redeemed a voucher the subscription of its product."""

    async def grant(self, voucher: VoucherKey, product: CatalogEntry) -> datetime:
        """
        Give ``voucher.redeemed_by`` ``product`` for its period from ``voucher.redeemed_at``.

        Returns:
            When the subscription ends.

        Raises:
            ApplicationError: it was not given
        """
        ...


def voucher_period_end(voucher: VoucherKey, product: CatalogEntry) -> datetime:
    """The end of the subscription a voucher gives: its product's period from the redemption."""
    return add_months(as_utc(voucher.redeemed_at), product.period_months)


def voucher_transaction_id(voucher: VoucherKey) -> str:
    """The id Adapty knows a redemption under: the key's ``uuid`` (never the key: Adapty's dashboard shows it)."""
    return voucher.uuid.hex


async def redeemed_voucher_of(transaction_id: str) -> VoucherKey | None:
    """The redeemed voucher Adapty knows under ``transaction_id`` (``voucher_transaction_id``); None for none."""
    try:
        voucher_uuid = UUID(hex=transaction_id)
    except ValueError:
        return None
    return await BaseVoucherUseCase.find_redeemed(voucher_uuid)


class AdaptyVoucherGrant:
    """
    The redemption as one non-renewing period of a subscription of the custom store ``store`` in Adapty,
    at the price the catalogue's ``voucher`` block gives.
    """

    def __init__(self, store: Store):
        """
        Args:
            store: the custom store vouchers are registered under (configured in Adapty)
        """
        self.store = store

    async def grant(self, voucher: VoucherKey, product: CatalogEntry) -> datetime:
        terms: Voucher = InstalledConfig.voucher()
        return await register_custom_store_period(CustomStorePeriod(
            store=self.store,
            user_id=voucher.redeemed_by,
            product=product,
            transaction_id=voucher_transaction_id(voucher),
            starts_at=as_utc(voucher.redeemed_at),
            ends_at=voucher_period_end(voucher, product),
            price_value=terms.reported_price,
            price_currency=terms.reported_currency,
        ))


def voucher_grant() -> VoucherGrant:
    """The grant redemption uses."""
    return AdaptyVoucherGrant(Store.VOUCHER)
