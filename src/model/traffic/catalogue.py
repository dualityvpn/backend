"""The backend's data packages, made of the product catalogue the process runs with.

The one place that turns catalogue values into `DataPackage`: the free plan's grants
(`plans.free`: `welcomeGb`, `recurringMb`, `recurringTtlDays`) and the data each product
gives (`products[].gbLimit`, `unlimited`, by its `internalPackageId`). Nothing else in the
backend holds an amount of data or a reset period of a package.
"""
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import replace
from datetime import timedelta

import duality_config
from duality_config.catalog import FreePlanGrant, InstalledConfig, Plans, Product

from model.payment.product_package import ProductPackage
from model.repr.data import GB, MB
from .package import DataPackage, PackageID, PackageType


class CatalogueError(ValueError):
    """The catalogue lacks a value the backend needs, or gives one package two amounts of data."""

    def __init__(self, problem: str):
        super().__init__(f"the catalogue in {duality_config.catalog_dir()} {problem}")


class PackageCatalogue:
    """Every package of the backend, by its id, with the amounts of the catalogue."""

    def __init__(self, packages: dict[PackageID, DataPackage]):
        self.packages = packages

    @classmethod
    def installed(cls) -> "PackageCatalogue":
        """The packages of the catalogue in `duality_config.catalog_dir()`."""
        return cls.of(InstalledConfig.products(), InstalledConfig.plans())

    @classmethod
    def of(cls, products: Sequence[Product], plans: Plans) -> "PackageCatalogue":
        """
        Raises:
            CatalogueError: a free-plan number is missing, a package of the backend is given by no
                product, or the products of one package give different amounts
            ValueError: a product names a package the backend does not have
        """
        free = cls._free_grant(plans)
        sold = cls._sold(products)
        default = DataPackage(
            id=PackageID.DEFAULT,
            type=PackageType.RECURRING,
            capacity=int(free.recurring_mb * MB),
            time_to_live=timedelta(days=free.recurring_ttl_days),
        )
        backend = {
            PackageID.DEFAULT: default,
            PackageID.WELCOME: DataPackage(
                id=PackageID.WELCOME,
                type=PackageType.CONSUMABLE,
                capacity=int(free.welcome_gb * GB),
                fallback_to=PackageID.DEFAULT,
            ),
            PackageID.CUSTOM: DataPackage(
                id=PackageID.CUSTOM,
                type=PackageType.CONSUMABLE,
                capacity=0,  # the amount is the operator's, given with each grant (`custom`)
                fallback_to=PackageID.DEFAULT,
            ),
            # The smallest one-time pack, for one reset period of the free plan.
            PackageID.GRACE_PERIOD: DataPackage(
                id=PackageID.GRACE_PERIOD,
                type=PackageType.CONSUMABLE,
                capacity=sold[PackageID.SMALL].capacity,
                time_to_live=default.time_to_live,
                fallback_to=PackageID.DEFAULT,
            ),
        }
        every = {**backend, **sold}
        return cls({package_id: every[package_id] for package_id in PackageID})

    @staticmethod
    def _free_grant(plans: Plans) -> FreePlanGrant:
        """The free plan's grant, as the config package types it."""
        try:
            return plans.free_grant
        except KeyError as missing:
            raise CatalogueError(f"lacks a number of the free plan: {missing.args[0]}") from missing

    @staticmethod
    def _sold(products: Sequence[Product]) -> dict[PackageID, DataPackage]:
        """The packages the catalogue's products give: a one-time pack its data, a subscription unlimited traffic."""
        amounts: dict[PackageID, set[int | None]] = defaultdict(set)
        for product in products:
            amounts[ProductPackage.of_product(product)].add(None if product.has_unlimited_data else product.gb_limit)
        packages: dict[PackageID, DataPackage] = {}
        for package_id in (package_id for package_id in PackageID if package_id.is_sold):
            if package_id not in amounts:
                raise CatalogueError(f"has no product whose internalPackageId is {package_id.name}")
            if len(amounts[package_id]) != 1:
                raise CatalogueError(f"gives package {package_id.name} different amounts: {amounts[package_id]}")
            (gb,) = amounts[package_id]
            packages[package_id] = (
                DataPackage(id=package_id, type=PackageType.CONSUMABLE, capacity=None) if gb is None
                else DataPackage(id=package_id, type=PackageType.CONSUMABLE, capacity=int(gb * GB),
                                 fallback_to=PackageID.DEFAULT)
            )
        return packages

    def package(self, package_id: PackageID) -> DataPackage:
        return self.packages[package_id]

    def custom(self, size: int) -> DataPackage:
        """The package of an amount an operator grants by hand, in bytes."""
        return replace(self.packages[PackageID.CUSTOM], capacity=size)


def package_factory(package_id: PackageID) -> DataPackage:
    """The package with this id, as the catalogue in use gives it."""
    return PackageCatalogue.installed().package(package_id)


def custom_package(size: int) -> DataPackage:
    """A package of `size` bytes, granted by hand."""
    return PackageCatalogue.installed().custom(size)


def available_packages() -> list[DataPackage]:
    """Every package, in the order of PackageID."""
    return list(PackageCatalogue.installed().packages.values())
