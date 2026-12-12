"""The backend runs on whatever catalogue the config has, not on Duality's own products.

The catalogue, its lookups and the access levels are duality-config's (`duality_config.catalog`)
and are tested there. What is the backend's own is which of its packages a product gives; the
example read here is the neutral catalogue duality-config ships (`example_catalog_path()`: seven
products, nine catalogue entries, invented store ids and prices), whose `internalPackageId`s are
all packages of the backend.
"""
from dataclasses import replace

import duality_config
import pytest
from duality_config.catalog import InstalledConfig

from model.payment.product_package import ProductPackage
from model.traffic.package import PackageID


@pytest.fixture
def example(monkeypatch):
    """The backend reading duality-config's example catalogue; what was read is dropped before and after."""
    monkeypatch.setenv(duality_config.CATALOG_ENV, duality_config.example_catalog_path())
    InstalledConfig.forget()
    yield InstalledConfig
    monkeypatch.delenv(duality_config.CATALOG_ENV)
    InstalledConfig.forget()


class TestPackageOfAProduct:

    def test_a_product_of_the_example_gives_the_package_it_names(self, example):
        entry = example.catalog().get_by_config_product_id("basic_yearly")

        assert ProductPackage.of(entry) is PackageID[entry.internal_package_id]

    def test_every_entry_of_the_example_gives_a_package(self, example):
        for entry in example.catalog().products:
            assert ProductPackage.of(entry) is PackageID[entry.internal_package_id]

    def test_every_entry_of_the_catalogue_in_use_gives_a_package(self):
        for entry in InstalledConfig.catalog().products:
            assert ProductPackage.of(entry) is PackageID[entry.internal_package_id]

    def test_a_package_the_backend_does_not_have_is_named_in_the_error(self, example):
        entry = example.catalog().get_by_config_product_id("basic_yearly")

        with pytest.raises(ValueError) as refused:
            ProductPackage.of(replace(entry, internal_package_id="GOLD"))

        assert entry.config_product_id in str(refused.value) and "'GOLD'" in str(refused.value)
