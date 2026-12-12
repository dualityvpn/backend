"""The products the tests buy, renew, refund and grant, picked from the catalogue the suite runs with.

The root conftest points DUALITY_CONFIG_CATALOG at the config package's example catalogue unless the
run names another directory. No test names a store id, price or number of a catalogue: it asks for a
product by what it is (a monthly Basic subscription, a one-time data package, the product sold for
Stars) and reads every id and price from the typed product it gets, so the suite passes on any
catalogue of the same shape.
"""
import re
from collections.abc import Callable
from datetime import timedelta

import duality_config
from duality_config.catalog import CatalogEntry, FreePlanGrant, InstalledConfig, PaymentMethod, Product, Store

from model.traffic.package import PackageID


class Catalogue:
    """Products of the catalogue in use, found by their properties."""

    # An ISO 8601 duration in days or weeks, the form the catalogue's trials take.
    _DURATION = re.compile(r"P(?:(?P<weeks>\d+)W)?(?:(?P<days>\d+)D)?")

    @staticmethod
    def products() -> list[Product]:
        return InstalledConfig.products()

    @classmethod
    def _first(cls, what: str, matches: Callable[[Product], bool]) -> Product:
        for product in cls.products():
            if matches(product):
                return product
        raise LookupError(f"the catalogue in {duality_config.catalog_dir()} has no {what}")

    @classmethod
    def subscription(cls, access_level: str, period_months: int) -> Product:
        """The subscription of an access level renewed every `period_months` months."""
        return cls._first(
            f"{access_level} subscription of {period_months} months",
            lambda p: p.access_level == access_level and p.period_months == period_months,
        )

    @classmethod
    def data_package(cls, package: PackageID) -> Product:
        """The one-time product that gives this backend package."""
        return cls._first(
            f"one-time product of package {package.name}",
            lambda p: p.period_months == 0 and p.internal_package_id == package.name,
        )

    @classmethod
    def sold_for_stars(cls) -> Product:
        """The first product with a Telegram Stars price."""
        return cls._first("product sold for Telegram Stars", lambda p: p.stores.telegram_stars is not None)

    @classmethod
    def not_sold_for_stars(cls) -> list[Product]:
        return [p for p in cls.products() if p.stores.telegram_stars is None]

    @classmethod
    def with_app_store_trial(cls) -> Product:
        """The first subscription with a free trial in the App Store."""
        return cls._first("subscription with an App Store trial",
                          lambda p: p.trial is not None and p.trial.app_store is not None)

    @classmethod
    def trial(cls, product: Product) -> timedelta:
        """The App Store trial of a product."""
        duration = cls._DURATION.fullmatch(product.trial.app_store)
        return timedelta(weeks=int(duration["weeks"] or 0), days=int(duration["days"] or 0))

    @staticmethod
    def free_grant() -> FreePlanGrant:
        """What the free plan gives (`plans.free`: welcomeGb, recurringMb, recurringTtlDays)."""
        return InstalledConfig.plans().free_grant

    @staticmethod
    def stars_price(product: Product) -> int:
        return product.stores.telegram_stars.price_stars

    @staticmethod
    def entry(product: Product) -> CatalogEntry:
        """The catalogue entry of a product as it is sold."""
        return InstalledConfig.catalog().get_by_config_product_id(product.id)

    @staticmethod
    def manual_grant(access_level: str) -> CatalogEntry | None:
        """The Adapty dashboard grant of an access level; None when the catalogue has none."""
        return InstalledConfig.catalog().get_manual_grant_by_access_level(access_level)

    @classmethod
    def payment_method(cls) -> PaymentMethod:
        """The first payment method of the catalogue."""
        methods = InstalledConfig.payment_methods()
        if not methods:
            raise LookupError(f"the catalogue in {duality_config.catalog_dir()} has no payment method")
        return methods[0]

    @staticmethod
    def store_product_id(product: Product, store: str) -> str:
        """
        The id a store reports the product under: a Stars purchase, a voucher and a payment method's custom store
        report its custom store id.
        """
        stores = product.stores
        if store in InstalledConfig.catalog().custom_stores:
            return stores.custom_store
        return {
            Store.APP_STORE.value: stores.app_store,
            Store.PLAY_STORE.value: stores.play_store,
            Store.STRIPE.value: stores.stripe.product_id,
        }[store]

    @staticmethod
    def play_base_plan_id(product: Product) -> str:
        """A Google Play base plan id for the product's events; the catalogue does not hold one."""
        return product.id.replace("_", "-")


# The products the tests use most, by what they are.
BASIC_MONTH = Catalogue.subscription("basic", 1)
BASIC_YEAR = Catalogue.subscription("basic", 12)
PREMIUM_MONTH = Catalogue.subscription("premium", 1)
PREMIUM_YEAR = Catalogue.subscription("premium", 12)
SMALL_PACKAGE = Catalogue.data_package(PackageID.SMALL)
MEDIUM_PACKAGE = Catalogue.data_package(PackageID.MEDIUM)
LARGE_PACKAGE = Catalogue.data_package(PackageID.LARGE)
STARS_PRODUCT = Catalogue.sold_for_stars()
# The custom store the payments with a payment method are registered in.
PAYMENT_METHOD_STORE = Catalogue.payment_method().adapty_store
