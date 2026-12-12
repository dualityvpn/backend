"""The products a voucher can give: the catalogue's subscriptions as they are sold (``get_voucher_products``)."""
from duality_config.catalog import CatalogEntry, InstalledConfig

from .exceptions import UnknownVoucherProduct


def voucher_product_or_none(product_id: str) -> CatalogEntry | None:
    """The subscription of this config product id a voucher gives; None when the catalogue has no such one."""
    return InstalledConfig.catalog().get_voucher_product(product_id)


def voucher_product(product_id: str) -> CatalogEntry:
    """
    The subscription of this config product id a voucher gives.

    Raises:
        UnknownVoucherProduct: not a subscription of the catalogue (a data pack, a manual grant, unknown)
    """
    product = voucher_product_or_none(product_id)
    if product is None:
        raise UnknownVoucherProduct()
    return product


def voucher_product_ids() -> list[str]:
    """The config product ids vouchers can be made of, in catalogue order."""
    return [product.config_product_id for product in InstalledConfig.catalog().get_voucher_products()]
