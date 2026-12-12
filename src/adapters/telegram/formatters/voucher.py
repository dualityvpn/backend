"""Formatters of the voucher commands of the operator bot."""
from decimal import Decimal
from html import escape

from usecases.api.voucher.models import CreateVoucherBatchResponse, VoucherBatchSummary

from .messages import in_messages

BATCH_USAGE = ("Usage: /voucher_batch <product> <count> <reseller> <wholesale_usd>\n"
               "wholesale_usd: what the reseller pays for one key, e.g. 4.50\nProducts: {products}")


class VoucherFormatter:
    """Texts of /voucher_batch and /voucher_stats. A key is never part of a message, only of the file."""

    BATCH_BOUNDS = ("Count must be 1..1000, the reseller letters, digits, _ - . and the wholesale price "
                    "of one key a positive USD amount with at most 2 decimals")

    @classmethod
    def batch_usage(cls, product_ids: list[str]) -> str:
        return BATCH_USAGE.format(products=", ".join(product_ids) or "none")

    @classmethod
    def batch_file_name(cls, batch: CreateVoucherBatchResponse) -> str:
        return f"vouchers-{batch.reseller}-{batch.product_id}-{batch.batch_id.hex[:8]}.txt"

    @classmethod
    def batch_file(cls, batch: CreateVoucherBatchResponse) -> bytes:
        """The keys, one per line."""
        return ("\n".join(batch.keys) + "\n").encode("utf-8")

    @classmethod
    def batch_caption(cls, batch: CreateVoucherBatchResponse) -> str:
        price: str = cls.price(batch.wholesale_price, batch.wholesale_currency)
        return (
            f"<b>{batch.count}</b> keys of <code>{escape(batch.product_id)}</code> "
            f"for <code>{escape(batch.reseller)}</code> at {price} a key\nBatch <code>{batch.batch_id}</code>\n"
            "The keys are in this file only."
        )

    @classmethod
    def price(cls, amount: Decimal, currency: str) -> str:
        """A wholesale price as the operator reads it: 4.50 USD."""
        return f"{amount:.2f} {currency}"

    @classmethod
    def stats(cls, batches: list[VoucherBatchSummary]) -> list[str]:
        """The batches, as messages of whole lines within Telegram's limit."""
        if not batches:
            return ["No voucher batches yet"]
        lines = ["<b>Voucher batches</b> (active / redeemed / revoked)"]
        for batch in batches:
            lines.append(
                f"{batch.created_at:%Y-%m-%d} <code>{escape(batch.reseller)}</code> "
                f"<code>{escape(batch.product_id)}</code>: {batch.active} / {batch.redeemed} / {batch.revoked} "
                f"of {batch.count} at {cls.price(batch.wholesale_price, batch.wholesale_currency)} "
                f"<code>{batch.batch_id.hex[:8]}</code>"
            )
        return in_messages(lines)
