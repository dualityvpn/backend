"""The backend's packages and their codes are made of the catalogue in use, and nothing else.

Every amount is read here from the typed catalogue (`InstalledConfig`), never written as a literal,
so the module passes on any catalogue of the same shape.
"""
from dataclasses import replace
from datetime import timedelta

import pytest
from duality_config.catalog import InstalledConfig, Parameters, Plans, Product
from pydantic import BaseModel, ValidationError

from model.payment.product_package import ProductPackage
from model.repr.data import GB, MB
from model.traffic.catalogue import CatalogueError, PackageCatalogue, custom_package, package_factory
from model.traffic.package import PackageID, PackageType
from model.traffic.package_code import (
    PackageCodes, StoredPackageID, UnknownPackageCode, package_code, package_of_code,
)
from tests.fakes.catalog import BASIC_MONTH, BASIC_YEAR, SMALL_PACKAGE, Catalogue


def one_time_products() -> list[Product]:
    return [product for product in Catalogue.products() if not product.has_unlimited_data]


def with_free_plan(plans: Plans, **numbers: int | float | None) -> Plans:
    """The plans with numbers of the free plan changed; a None removes the number."""
    free = plans.plans["free"]
    values = {**free.parameters.values, **numbers}
    values = {name: value for name, value in values.items() if value is not None}
    return Plans(plans={**plans.plans, "free": replace(free, parameters=Parameters(values=values))})


class TestPackagesAreTheCatalogues:

    @pytest.mark.parametrize("product", one_time_products(), ids=lambda p: p.id)
    def test_a_one_time_pack_gives_the_data_of_its_product(self, product):
        package = package_factory(ProductPackage.of_product(product))
        assert package.size == int(product.gb_limit * GB)
        assert package.type == PackageType.CONSUMABLE
        assert package.time_to_live is None
        assert package.fallback_to == PackageID.DEFAULT

    @pytest.mark.parametrize("product", [p for p in Catalogue.products() if p.has_unlimited_data], ids=lambda p: p.id)
    def test_a_subscription_gives_unlimited_traffic(self, product):
        package = package_factory(ProductPackage.of_product(product))
        assert package.is_unlimited()
        assert package.fallback_to is None

    def test_the_grace_period_is_the_small_pack_for_one_reset_period(self):
        grace = package_factory(PackageID.GRACE_PERIOD)
        assert grace.size == int(SMALL_PACKAGE.gb_limit * GB)
        assert grace.time_to_live == timedelta(days=Catalogue.free_grant().recurring_ttl_days)
        assert grace.fallback_to == PackageID.DEFAULT

    def test_a_custom_package_has_the_amount_it_is_given(self):
        package = custom_package(size=int(4 * MB))
        assert (package.id, package.size, package.time_to_live, package.fallback_to) == (
            PackageID.CUSTOM, int(4 * MB), None, PackageID.DEFAULT)

    def test_the_reset_period_and_the_recurring_grant_follow_the_free_plan(self):
        plans = with_free_plan(InstalledConfig.plans(), recurringTtlDays=1, recurringMb=7)
        default = PackageCatalogue.of(InstalledConfig.products(), plans).package(PackageID.DEFAULT)
        assert (default.time_to_live, default.size) == (timedelta(days=1), int(7 * MB))


class TestACatalogueTheBackendCannotRunOn:

    @pytest.mark.parametrize("name", ["welcomeGb", "recurringMb", "recurringTtlDays"])
    def test_a_missing_free_plan_number(self, name):
        plans = with_free_plan(InstalledConfig.plans(), **{name: None})
        with pytest.raises(CatalogueError, match=f"plans.free has no {name}"):
            PackageCatalogue.of(InstalledConfig.products(), plans)

    def test_no_product_gives_a_package(self):
        products = [p for p in InstalledConfig.products() if p.internal_package_id != PackageID.LARGE.name]
        with pytest.raises(CatalogueError, match="LARGE"):
            PackageCatalogue.of(products, InstalledConfig.plans())
        with pytest.raises(CatalogueError, match="LARGE"):
            PackageCodes.of(products)

    def test_two_products_of_a_package_give_different_amounts(self):
        other = replace(SMALL_PACKAGE, id="another_small", gb_limit=SMALL_PACKAGE.gb_limit + 1)
        with pytest.raises(CatalogueError, match="SMALL"):
            PackageCatalogue.of([*InstalledConfig.products(), other], InstalledConfig.plans())


class TestCodes:

    @pytest.mark.parametrize("package_id", list(PackageID), ids=lambda p: p.name)
    def test_every_package_has_a_code_that_reads_back(self, package_id):
        assert package_of_code(package_code(package_id)) == package_id

    @pytest.mark.parametrize("product", one_time_products(), ids=lambda p: p.id)
    def test_a_one_time_pack_is_coded_as_its_app_store_id(self, product):
        assert package_code(ProductPackage.of_product(product)) == product.stores.app_store

    def test_a_package_of_two_products_is_coded_as_the_shorter_periods(self):
        assert ProductPackage.of_product(BASIC_MONTH) == ProductPackage.of_product(BASIC_YEAR)
        assert package_code(ProductPackage.of_product(BASIC_YEAR)) == BASIC_MONTH.stores.app_store

    def test_the_backends_own_packages_keep_their_codes(self):
        for package_id, code in PackageCodes.BACKEND.items():
            assert package_code(package_id) == code

    @pytest.mark.parametrize("text", ["SMALL", "", BASIC_YEAR.stores.app_store])
    def test_a_name_or_another_store_id_is_no_code(self, text):
        with pytest.raises(UnknownPackageCode):
            package_of_code(text)


class Stored(BaseModel):
    package: StoredPackageID


class TestStoredPackageID:

    def test_a_document_holds_the_code(self):
        stored = Stored(package=PackageID.SMALL)
        assert stored.model_dump(mode="json") == {"package": package_code(PackageID.SMALL)}
        assert stored.model_dump() == {"package": PackageID.SMALL}

    def test_a_document_is_read_from_the_code(self):
        assert Stored.model_validate({"package": package_code(PackageID.MEDIUM)}).package == PackageID.MEDIUM
        assert Stored.model_validate_json(f'{{"package": "{package_code(PackageID.WELCOME)}"}}').package \
            == PackageID.WELCOME

    def test_a_name_is_refused(self):
        with pytest.raises(ValidationError):
            Stored.model_validate({"package": PackageID.SMALL.name})
