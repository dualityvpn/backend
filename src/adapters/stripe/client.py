from decimal import Decimal

import duality_config
from model.traffic.package import PackageID
from model.traffic.package_code import package_code
from duality_config.catalog import CatalogEntry, InstalledConfig
from model.payment.product_package import ProductPackage
from .models import StripePackagePrice
from sdk.usecase.exception import ApplicationError


class StripeClient:
    def __init__(self, api_key: str):
        self.api_key = api_key

    async def get_package_price(self, package_id: PackageID) -> StripePackagePrice:
        """Get the price of a package from duality-config (no Stripe call)."""
        mapping = self._get_product_mapping(package_id)
        return self._build_price_from_mapping(mapping)

    def _get_product_mapping(self, package_id: PackageID) -> CatalogEntry:
        """Get product mapping, excluding manual grants."""
        for product in InstalledConfig.catalog().products:
            if ProductPackage.of(product) == package_id and not product.is_manual_grant:
                return product
        raise ApplicationError(
            status=404,
            message=f"Package '{package_code(package_id)}' not found in product catalog."
        )

    def _build_price_from_mapping(self, mapping: CatalogEntry) -> StripePackagePrice:
        """Build StripePackagePrice, reading the canonical price live from duality-config.

        The price is looked up by config product id, never by Stripe price id:
        price ids are replaced whenever a price changes.
        """
        try:
            if mapping.config_product_id is None:
                raise duality_config.ProductNotFound(package_code(ProductPackage.of(mapping)))
            amount = Decimal(str(duality_config.price_usd(mapping.config_product_id)))
        except duality_config.ProductNotFound:
            raise ApplicationError(
                status=404,
                message=(
                    f"No canonical price in duality-config for package "
                    f"'{package_code(ProductPackage.of(mapping))}' (product '{mapping.config_product_id}')."
                ),
            )
        return StripePackagePrice(
            package_id=package_code(ProductPackage.of(mapping)),
            product_id=mapping.stripe_product_id,
            price_id=mapping.stripe_price_id,
            amount=amount,
            currency="USD",
        )
