"""
The invoice payload of a Stars purchase: dv2:<product_id>:<account hex>:<subscription nonce> (dv1 has no nonce);
dv3:<product_id>:<account hex>:<nonce>:<percent> is a one-off invoice at a partner follower's discount of percent.
"""
import re
import secrets
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal
from uuid import UUID

from duality_config.catalog import discounted_stars

CENT = Decimal("0.01")

PAYLOAD_VERSION = "dv2"
DISCOUNTED_VERSION = "dv3"
_PAYLOAD = re.compile(r"^dv1:([a-z0-9_]{1,48}):([0-9a-f]{32})$|^dv2:([a-z0-9_]{1,48}):([0-9a-f]{32}):([0-9a-f]{16})$"
                      r"|^dv3:([a-z0-9_]{1,48}):([0-9a-f]{32}):([0-9a-f]{16}):([1-9][0-9]?)$")


def new_nonce() -> str:
    return secrets.token_hex(8)


@dataclass(frozen=True)
class InvoicePayload:
    product_id: str
    user_id: UUID
    # None: a dv1 payload (no subscription nonce).
    nonce: str | None = field(default=None)
    # Percent off the price: a dv3 payload, a one-off invoice at a follower's discount. None: the full price.
    discount_percent: int | None = field(default=None)

    def __str__(self) -> str:
        if self.nonce is None:
            return f"dv1:{self.product_id}:{self.user_id.hex}"
        if self.discount_percent is not None:
            return f"{DISCOUNTED_VERSION}:{self.product_id}:{self.user_id.hex}:{self.nonce}:{self.discount_percent}"
        return f"{PAYLOAD_VERSION}:{self.product_id}:{self.user_id.hex}:{self.nonce}"

    def price_stars(self, full_price_stars: int) -> int:
        """What the invoice charges, in Stars: the product's price, less the discount of a dv3 payload."""
        if self.discount_percent is None:
            return full_price_stars
        return discounted_stars(full_price_stars, self.discount_percent)

    def price_usd(self, full_price_usd: float) -> float:
        """The USD price Adapty records for the invoice: the product's, less the discount of a dv3 payload."""
        if self.discount_percent is None:
            return full_price_usd
        discounted = Decimal(str(full_price_usd)) * (100 - self.discount_percent) / 100
        return float(discounted.quantize(CENT, ROUND_HALF_UP))

    @classmethod
    def new(cls, product_id: str, user_id: UUID) -> "InvoicePayload":
        """The payload of a new invoice link: a new subscription."""
        return cls(product_id=product_id, user_id=user_id, nonce=new_nonce())

    @classmethod
    def discounted(cls, product_id: str, user_id: UUID, percent: int) -> "InvoicePayload":
        """The payload of a new one-off invoice at a follower's discount of ``percent``."""
        return cls(product_id=product_id, user_id=user_id, nonce=new_nonce(), discount_percent=percent)

    @classmethod
    def parse(cls, text: str | None) -> "InvoicePayload | None":
        """
        Args:
            text: The ``invoice_payload`` Telegram reported

        Returns:
            The payload, or None when the text is in neither format
        """
        match = _PAYLOAD.fullmatch(text or "")
        if not match:
            return None
        if match.group(1):
            return cls(product_id=match.group(1), user_id=UUID(hex=match.group(2)))
        if match.group(3):
            return cls(product_id=match.group(3), user_id=UUID(hex=match.group(4)), nonce=match.group(5))
        return cls(product_id=match.group(6), user_id=UUID(hex=match.group(7)), nonce=match.group(8),
                   discount_percent=int(match.group(9)))
