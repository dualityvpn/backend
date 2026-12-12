"""Which of the backend's packages a product of the catalog gives."""
from duality_config.catalog import CatalogEntry, Product

from model.traffic.package import PackageID


class ProductPackage:
    """The config names the package (`internalPackageId`); the packages themselves are the backend's."""

    @classmethod
    def of(cls, product: CatalogEntry) -> PackageID:
        """The package of a catalogue entry (a product as sold, granted by hand or in Stripe test mode)."""
        return cls._named(product.internal_package_id, product.config_product_id or product.adapty_product_id)

    @classmethod
    def of_product(cls, product: Product) -> PackageID:
        """The package of a product of `products.json`."""
        return cls._named(product.internal_package_id, product.id)

    @staticmethod
    def _named(internal_package_id: str, product_id: str | None) -> PackageID:
        try:
            return PackageID[internal_package_id]
        except KeyError as error:
            raise ValueError(
                f"duality-config product '{product_id}' names "
                f"a package the backend does not have: internalPackageId={internal_package_id!r}"
            ) from error
