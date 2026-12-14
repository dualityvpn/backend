"""The product catalog is a view of duality-config, not a second copy of it.

Ids and prices are taken from the catalogue in use (`duality_config.products()`), never
written here: the tests hold for any catalogue, the package's example and the deployed one.
"""
import asyncio
import re
from decimal import Decimal
from pathlib import Path

import pytest


import duality_config

from adapters.stripe.client import StripeClient
from duality_config.catalog import InstalledConfig, ProductCatalog
from model.payment.adapty_pseudo_product import AdaptyPseudoProduct
from model.payment.product_package import ProductPackage
from model.traffic.package import PackageID
from model.traffic.package_code import package_code
from tests.fakes.catalog import PAYMENT_METHOD_STORE
from sdk.usecase.exception import ApplicationError
from usecases.api.subscription.adapty_v2.handlers.package_handler import PackageHandler

SRC_DIR = Path(__file__).resolve().parents[2] / "src"

CONFIG_PRODUCTS = duality_config.products()
CONFIG_IDS = [p["id"] for p in CONFIG_PRODUCTS]

# What the config says about manual grants and test-mode copies, read through its typed model.
CONFIG_MODELS = InstalledConfig.products()
MANUAL_GRANT_PRODUCTS = {p.stores.adapty: p.id for p in CONFIG_MODELS if p.stores.adapty}
STRIPE_TEST_MODE_PRODUCTS = {p.id: p.stores.stripe.test_mode for p in CONFIG_MODELS if p.stores.stripe.test_mode}

# Replaced Stripe price id -> config product (`stores.stripe.supersededPriceIds`).
SUPERSEDED = {old: p.id for p in CONFIG_MODELS for old in p.stores.stripe.superseded_price_ids}


def _stripe(product: dict) -> dict:
    return product["stores"]["stripe"]


def _superseded(product: dict) -> list:
    return list(_stripe(product).get("supersededPriceIds") or [])


def _entry(config_id: str):
    """The catalog entry built from a config product (not its test-mode copy)."""
    stripe_product_id = _stripe(duality_config.product(id=config_id))["productId"]
    entry = InstalledConfig.catalog().get_by_vendor_product_id(stripe_product_id, "stripe")
    assert entry is not None, f"{config_id} is missing from the catalog"
    return entry


@pytest.fixture(params=CONFIG_PRODUCTS, ids=CONFIG_IDS)
def config_product(request) -> dict:
    return request.param


class TestCatalogIsAViewOfTheConfig:
    def test_config_has_products(self):
        assert CONFIG_PRODUCTS

    def test_catalog_size(self):
        assert len(InstalledConfig.catalog().products) == (
            len(CONFIG_PRODUCTS) + len(MANUAL_GRANT_PRODUCTS) + len(STRIPE_TEST_MODE_PRODUCTS)
        )

    def test_entry_mirrors_the_config_product(self, config_product):
        entry = _entry(config_product["id"])
        stores = config_product["stores"]

        assert entry.config_product_id == config_product["id"]
        assert entry.access_level == config_product["accessLevel"]
        assert ProductPackage.of(entry).name == config_product["internalPackageId"]
        assert entry.app_store_product_id == stores["appStore"]
        assert entry.play_store_product_id == stores["playStore"]
        assert entry.custom_store_product_id == stores["customStore"]
        assert entry.stripe_product_id == _stripe(config_product)["productId"]
        assert entry.stripe_price_id == _stripe(config_product)["priceId"]
        assert list(entry.superseded_stripe_price_ids) == _superseded(config_product)
        assert not entry.is_manual_grant
        assert entry.adapty_product_id is None

    def test_resolves_by_every_store_id(self, config_product):
        entry = _entry(config_product["id"])
        stores = config_product["stores"]

        for vendor_product_id, store in (
            (stores["appStore"], "app_store"),
            (stores["playStore"], "play_store"),
            (stores["customStore"], PAYMENT_METHOD_STORE),
            (_stripe(config_product)["productId"], "stripe"),
        ):
            assert InstalledConfig.catalog().resolve_product(vendor_product_id, store) is entry
            assert PackageHandler.resolve_product(vendor_product_id, store) is entry

    def test_resolves_by_current_stripe_price_id(self, config_product):
        """What a new buyer's Adapty event carries: prod_ + the current price_."""
        entry = _entry(config_product["id"])
        stripe = _stripe(config_product)

        assert InstalledConfig.catalog().get_by_stripe_price_id(stripe["priceId"]) is entry
        assert InstalledConfig.catalog().resolve_product(
            stripe["productId"], "stripe", base_plan_id=stripe["priceId"]
        ) is entry

    def test_resolves_by_every_superseded_stripe_price_id(self, config_product):
        """What an existing subscriber's renewal carries: prod_ + an old price_."""
        entry = _entry(config_product["id"])
        stripe = _stripe(config_product)

        for old_price_id in _superseded(config_product):
            assert InstalledConfig.catalog().get_by_stripe_price_id(old_price_id) is entry
            assert InstalledConfig.catalog().resolve_product(
                stripe["productId"], "stripe", base_plan_id=old_price_id
            ) is entry
            assert PackageHandler.resolve_and_validate(
                stripe["productId"], "stripe", base_plan_id=old_price_id
            ) == (entry, ProductPackage.of(entry))

    def test_unknown_price_id_falls_back_to_the_stripe_product_id(self, config_product):
        entry = _entry(config_product["id"])

        assert InstalledConfig.catalog().resolve_product(
            _stripe(config_product)["productId"], "stripe", base_plan_id="price_1NotInTheConfig"
        ) is entry

    def test_unknown_price_id_and_unknown_product_id_do_not_resolve(self):
        assert InstalledConfig.catalog().resolve_product(
            "prod_NotInTheConfig", "stripe", base_plan_id="price_1NotInTheConfig"
        ) is None

    def test_the_catalogue_lists_replaced_prices(self):
        """duality-config >= v1.6.0 carries `stores.stripe.supersededPriceIds`."""
        assert SUPERSEDED

    @pytest.mark.parametrize("old_price_id,config_id", sorted(SUPERSEDED.items()))
    def test_replaced_prices_still_resolve(self, old_price_id, config_id):
        """Fails against duality-config < v1.6.0, which does not list superseded ids."""
        entry = InstalledConfig.catalog().get_by_stripe_price_id(old_price_id)

        assert entry is not None, (
            f"{old_price_id} does not resolve: duality-config "
            f"{duality_config.version()} has no stores.stripe.supersededPriceIds for it"
        )
        assert entry is _entry(config_id)
        assert entry.stripe_price_id != old_price_id

    def test_a_price_id_never_identifies_two_products(self):
        seen = {}
        for product in CONFIG_PRODUCTS:
            for price_id in (_stripe(product)["priceId"], *_superseded(product)):
                assert seen.setdefault(price_id, product["id"]) == product["id"]


class TestPricesComeFromTheConfig:
    @staticmethod
    def _price(package_id: PackageID):
        return asyncio.run(StripeClient(api_key="unused").get_package_price(package_id))

    def test_amount_of_every_product_equals_the_config(self, config_product):
        entry = _entry(config_product["id"])

        price = StripeClient(api_key="unused")._build_price_from_mapping(entry)

        assert price.amount == Decimal(str(config_product["priceUSD"]))
        assert price.currency == "USD"
        assert price.product_id == _stripe(config_product)["productId"]
        assert price.price_id == _stripe(config_product)["priceId"]
        assert price.package_id == package_code(ProductPackage.of(entry))

    def test_every_sold_package_has_a_price(self):
        """Every package of the config is priced as its first config product."""
        first_by_package = {}
        for product in CONFIG_PRODUCTS:
            first_by_package.setdefault(product["internalPackageId"], product)

        assert first_by_package
        for package_name, product in first_by_package.items():
            price = self._price(PackageID[package_name])
            assert price.amount == Decimal(str(product["priceUSD"]))
            assert price.price_id == _stripe(product)["priceId"]

    def test_test_mode_copy_is_priced_as_the_product_it_mirrors(self):
        for config_id, test_ids in STRIPE_TEST_MODE_PRODUCTS.items():
            entry = InstalledConfig.catalog().get_by_stripe_price_id(test_ids.price_id)
            price = StripeClient(api_key="unused")._build_price_from_mapping(entry)
            assert price.amount == Decimal(str(duality_config.price_usd(config_id)))

    @pytest.mark.parametrize(
        "package_id", [PackageID.DEFAULT, PackageID.WELCOME, PackageID.GRACE_PERIOD, PackageID.CUSTOM]
    )
    def test_package_that_is_not_sold_is_a_404(self, package_id):
        with pytest.raises(ApplicationError) as error:
            self._price(package_id)
        assert error.value.status == 404

    def test_manual_grant_has_no_price(self):
        grant = InstalledConfig.catalog().get_manual_grant_by_access_level("premium")
        with pytest.raises(ApplicationError) as error:
            StripeClient(api_key="unused")._build_price_from_mapping(grant)
        assert error.value.status == 404


class TestBackendOnlyEntries:
    """What the config does not carry: manual grants and Stripe test-mode copies."""

    def test_the_catalogue_has_a_manual_grant(self):
        assert MANUAL_GRANT_PRODUCTS

    def test_manual_grants_mirror_their_config_product(self):
        grants = []
        for adapty_id, config_id in MANUAL_GRANT_PRODUCTS.items():
            grant = InstalledConfig.catalog().resolve_product(adapty_id, "adapty")
            sold = _entry(config_id)
            assert (grant.access_level, ProductPackage.of(grant)) == (sold.access_level, ProductPackage.of(sold))
            assert grant.is_manual_grant
            assert grant.config_product_id is None
            assert grant.adapty_product_id == adapty_id
            assert grant.stripe_product_id == grant.stripe_price_id == adapty_id
            assert grant.app_store_product_id == grant.play_store_product_id == adapty_id
            assert grant.custom_store_product_id == adapty_id
            grants.append(grant)
        assert [p for p in InstalledConfig.catalog().products if p.is_manual_grant] == grants

    def test_server_side_grant_path_unchanged(self):
        assert AdaptyPseudoProduct.SERVER_SIDE == "adapty_server_side_product"
        for adapty_id in MANUAL_GRANT_PRODUCTS:
            grant = InstalledConfig.catalog().resolve_product(adapty_id, "adapty")
            assert InstalledConfig.catalog().get_manual_grant_by_access_level(grant.access_level) is grant
        assert InstalledConfig.catalog().get_manual_grant_by_access_level("free") is None
        for store in ("adapty", "stripe", "app_store", "play_store", PAYMENT_METHOD_STORE):
            assert InstalledConfig.catalog().resolve_product(AdaptyPseudoProduct.SERVER_SIDE, store) is None

    def test_test_mode_copies_mirror_their_config_product(self):
        assert set(STRIPE_TEST_MODE_PRODUCTS) <= set(CONFIG_IDS)
        for config_id, test_ids in STRIPE_TEST_MODE_PRODUCTS.items():
            live = _entry(config_id)
            copy = InstalledConfig.catalog().resolve_product(
                test_ids.product_id, "stripe", base_plan_id=test_ids.price_id)

            assert copy is not None and copy is not live
            assert copy is InstalledConfig.catalog().resolve_product(test_ids.product_id, "stripe")
            assert (copy.access_level, ProductPackage.of(copy)) == (live.access_level, ProductPackage.of(live))
            assert copy.app_store_product_id == live.app_store_product_id + ".test"
            assert copy.superseded_stripe_price_ids == ()


STRIPE_ID_LITERAL = re.compile(r"\b(?:price_1|prod_)[A-Za-z0-9]{8,}\b")


class TestNoSecondCopyOfTheConfig:
    """Guard: ids of config products must not be written into src/ again."""

    @staticmethod
    def _literals() -> dict:
        found = {}
        for path in sorted(SRC_DIR.rglob("*")):
            if not path.is_file() or path.suffix not in {".py", ".json", ".html", ".txt", ".yaml", ".yml"}:
                continue
            for literal in STRIPE_ID_LITERAL.findall(path.read_text("utf-8", errors="ignore")):
                found.setdefault(literal, set()).add(str(path.relative_to(SRC_DIR)))
        return found

    def test_guard_pattern_matches_the_shape_of_stripe_ids(self):
        for stripe_id in ("prod_" + "Ab1" * 5, "price_1" + "Ab1" * 8):
            assert STRIPE_ID_LITERAL.fullmatch(stripe_id), stripe_id
        assert list(SRC_DIR.rglob("*.py")), "the scan found nothing: is SRC_DIR right?"

    def test_no_config_stripe_id_is_a_literal_in_src(self):
        config_ids = set()
        for product in CONFIG_PRODUCTS:
            config_ids |= {_stripe(product)["productId"], _stripe(product)["priceId"],
                           *_superseded(product)}
        sources = {
            str(path.relative_to(SRC_DIR)): path.read_text("utf-8", errors="ignore")
            for path in sorted(SRC_DIR.rglob("*"))
            if path.is_file() and path.suffix in {".py", ".json", ".html", ".txt", ".yaml", ".yml"}
        }

        copied = {i: names for i in sorted(config_ids) if (names := [n for n, text in sources.items() if i in text])}
        assert not copied, f"read these from duality-config instead: {copied}"

    def test_no_stripe_id_is_a_literal_in_src(self):
        """A prod_/price_ literal is a product the config should describe, test-mode copies included."""
        assert not self._literals()
