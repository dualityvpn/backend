"""What an operator should look at before paying a partner: patterns of his sales that self-dealing leaves."""
from datetime import datetime, timedelta
from enum import StrEnum
from uuid import UUID

from sdk.datetimes import as_utc

from .sale import PartnerSale, PartnerSaleKind
from .wallet import is_evm_address

# First payments of a partner's customers this close together are a burst...
BURST_WINDOW = timedelta(hours=24)
# ...when there are at least this many customers and more than this share of them paid first within one window.
BURST_MIN_ACCOUNTS = 3
BURST_SHARE = 0.5


class PayoutFlag(StrEnum):
    """A reason to check a payout request before paying it."""

    # Most of the partner's customers made their first payment within BURST_WINDOW of each other.
    FIRST_PAYMENTS_BURST = "first_payments_burst"
    # Two or more of the partner's accounts were paid by one store purchase (one original transaction): one
    # Apple ID or Google account paid for several accounts.
    SHARED_STORE_PURCHASE = "shared_store_purchase"
    # The request goes to an address that is no USDC (Polygon PoS) one: a TRC-20 address of the USDT payouts. It is
    # never paid; reject it, and the partner requests again once he has set a USDC address.
    WALLET_NOT_PAYABLE = "wallet_not_payable"


def largest_burst(moments: list[datetime]) -> int:
    """The most of ``moments`` within one BURST_WINDOW."""
    ordered = sorted(as_utc(moment) for moment in moments)
    largest, start = 0, 0
    for end, moment in enumerate(ordered):
        while moment - ordered[start] > BURST_WINDOW:
            start += 1
        largest = max(largest, end - start + 1)
    return largest


def payout_flags(sales: list[PartnerSale]) -> list[PayoutFlag]:
    """The flags of a campaign by all its sales and refunds."""
    paid = [sale for sale in sales if sale.kind == PartnerSaleKind.SALE]
    flags: list[PayoutFlag] = []
    first_payments = [sale.occurred_at for sale in paid if sale.payment_number == 1]
    if len(first_payments) >= BURST_MIN_ACCOUNTS and largest_burst(first_payments) > BURST_SHARE * len(first_payments):
        flags.append(PayoutFlag.FIRST_PAYMENTS_BURST)
    accounts_of_purchase: dict[str, set[UUID]] = {}
    for sale in paid:
        accounts_of_purchase.setdefault(sale.original_transaction_id, set()).add(sale.user_id)
    if any(len(accounts) > 1 for accounts in accounts_of_purchase.values()):
        flags.append(PayoutFlag.SHARED_STORE_PURCHASE)
    return flags


def wallet_flags(wallet: str) -> list[PayoutFlag]:
    """The flags of a payout request by the wallet it was made to."""
    return [] if is_evm_address(wallet) else [PayoutFlag.WALLET_NOT_PAYABLE]
