"""The string a package is stored and exchanged under, and its conversion to and from `PackageID`.

Redis (a user's current package), MongoDB (referral codes and records, deferred rewards, processed
Adapty events), the API responses and the answer to an Adapty webhook carry a package as its code. The codes are those the backend has always written, so stored
documents stay readable without a migration; the domain names packages by `PackageID` only.
"""
from collections.abc import Sequence
from typing import Annotated, Any, ClassVar

from duality_config.catalog import InstalledConfig, Product
from pydantic import GetCoreSchemaHandler, GetJsonSchemaHandler
from pydantic.json_schema import JsonSchemaValue
from pydantic_core import CoreSchema, core_schema

from model.payment.product_package import ProductPackage
from .catalogue import CatalogueError
from .package import PackageID


class UnknownPackageCode(ValueError):
    """A string that is the code of no package."""


class PackageCodes:
    """
    A package the catalogue gives is coded as the App Store id of its product; a package given by
    several products (a plan sold by the month and by the year) as that of the product with the
    shortest period. The packages the backend grants by itself have codes of their own.
    """

    BACKEND: ClassVar[dict[PackageID, str]] = {
        PackageID.DEFAULT: "bandwidth.default",
        PackageID.WELCOME: "bandwidth.welcome",
        PackageID.CUSTOM: "bandwidth.admin",
        PackageID.GRACE_PERIOD: "bandwidth.grace_period",
    }

    def __init__(self, codes: dict[PackageID, str]):
        self._codes = codes
        self._packages = {code: package_id for package_id, code in codes.items()}
        if len(self._packages) != len(codes):
            raise CatalogueError(f"gives two packages one code: {codes}")

    @classmethod
    def installed(cls) -> "PackageCodes":
        """The codes of the catalogue in `duality_config.catalog_dir()`."""
        return cls.of(InstalledConfig.products())

    @classmethod
    def of(cls, products: Sequence[Product]) -> "PackageCodes":
        """
        Raises:
            CatalogueError: a package of the backend is given by no product, or two share a code
            ValueError: a product names a package the backend does not have
        """
        sold: dict[PackageID, str] = {}
        # sorted() keeps the catalogue's order between products of the same period.
        for product in sorted(products, key=lambda p: p.period_months):
            sold.setdefault(ProductPackage.of_product(product), product.stores.app_store)
        codes: dict[PackageID, str] = {}
        for package_id in PackageID:
            if package_id.is_sold and package_id not in sold:
                raise CatalogueError(f"has no product whose internalPackageId is {package_id.name}")
            codes[package_id] = sold[package_id] if package_id.is_sold else cls.BACKEND[package_id]
        return cls(codes)

    def code(self, package_id: PackageID) -> str:
        return self._codes[package_id]

    def package(self, code: str) -> PackageID:
        """
        Raises:
            UnknownPackageCode: the string is the code of no package
        """
        if code not in self._packages:
            raise UnknownPackageCode(f"no package has the code {code!r}")
        return self._packages[code]


def package_code(package_id: PackageID) -> str:
    """The code of a package in the catalogue in use."""
    return PackageCodes.installed().code(package_id)


def package_of_code(code: str) -> PackageID:
    """The package of a code in the catalogue in use.

    Raises:
        UnknownPackageCode: the string is the code of no package
    """
    return PackageCodes.installed().package(code)


class _AsCode:
    """Pydantic schema of a `PackageID` that is read from and written as its code."""

    def __get_pydantic_core_schema__(self, source: Any, handler: GetCoreSchemaHandler) -> CoreSchema:
        return core_schema.union_schema(
            [
                core_schema.is_instance_schema(PackageID),
                core_schema.no_info_after_validator_function(package_of_code, core_schema.str_schema()),
            ],
            serialization=core_schema.plain_serializer_function_ser_schema(
                package_code, return_schema=core_schema.str_schema(), when_used="json"),
        )

    def __get_pydantic_json_schema__(self, schema: CoreSchema, handler: GetJsonSchemaHandler) -> JsonSchemaValue:
        return handler(core_schema.str_schema())


# A package in a stored document, a request or a response: its code there, a PackageID in the code.
StoredPackageID = Annotated[PackageID, _AsCode()]
