"""Tests for product mapping functionality."""
import pytest
from datetime import datetime, UTC
from uuid import uuid4

from duality_config.catalog import CatalogEntry, InstalledConfig, ProductCatalog, Store
from model.payment.product_package import ProductPackage
from model.traffic.package import PackageID
from model.traffic.package_code import package_code
from adapters.adapty.event import EventModel, AdaptyEventType, EventProperties
from usecases.api.subscription.adapty_v2.handlers.package_handler import (
    PackageHandler,
    InvalidPackageError
)
from usecases.api.subscription.adapty_v2.validators.event_validator import EventValidator
from tests.adapty_v2.adapty_fakes import BASIC_GRANT, DASHBOARD_PREMIUM, AccessLevel
from tests.fakes.catalog import (
    BASIC_MONTH, BASIC_YEAR, LARGE_PACKAGE, MEDIUM_PACKAGE, PREMIUM_MONTH, SMALL_PACKAGE, Catalogue,
)

# A product sold on a new Stripe price whose subscribers still renew on the replaced one.
REPRICED = next(p for p in Catalogue.products() if p.stores.stripe.superseded_price_ids)
REPLACED_PRICE = REPRICED.stores.stripe.superseded_price_ids[0]


class TestProductCatalog:
    """Test product catalog lookup functionality."""

    def test_catalog_has_all_products(self):
        """Test that catalog contains all expected products."""
        # every product as sold + its manual grant + its test-mode copy, where it has them
        products = Catalogue.products()
        assert len(InstalledConfig.catalog().products) == len(products) + sum(
            (p.stores.adapty is not None) + (p.stores.stripe.test_mode is not None) for p in products
        )

    def test_resolve_app_store_product(self):
        """Test resolving a product from App Store."""
        product = InstalledConfig.catalog().get_by_vendor_product_id(
            vendor_product_id=BASIC_YEAR.stores.app_store,
            store="app_store"
        )

        assert product is not None
        assert product.access_level == AccessLevel.BASIC
        assert ProductPackage.of(product) == PackageID.RECCURENT_BASIC

    def test_resolve_play_store_product(self):
        """Test resolving a product from Play Store."""
        product = InstalledConfig.catalog().get_by_vendor_product_id(
            vendor_product_id=PREMIUM_MONTH.stores.play_store,
            store="play_store"
        )

        assert product is not None
        assert product.access_level == AccessLevel.PREMIUM
        assert ProductPackage.of(product) == PackageID.RECURRENT_MEDIUM

    def test_resolve_stripe_product_by_product_id(self):
        """Test resolving a Stripe product by product ID."""
        product = InstalledConfig.catalog().get_by_vendor_product_id(
            vendor_product_id=BASIC_YEAR.stores.stripe.product_id,
            store="stripe"
        )

        assert product is not None
        assert product.stripe_product_id == BASIC_YEAR.stores.stripe.product_id
        assert product.access_level == AccessLevel.BASIC

    def test_resolve_stripe_product_by_price_id(self):
        """Test resolving a Stripe product by price ID."""
        product = InstalledConfig.catalog().get_by_stripe_price_id(
            price_id=REPLACED_PRICE
        )

        # A superseded price: existing subscribers still renew on it.
        assert product is not None
        assert product.stripe_product_id == REPRICED.stores.stripe.product_id
        assert REPLACED_PRICE in product.superseded_stripe_price_ids
        assert product.access_level == REPRICED.access_level

    def test_resolve_product_prefers_stripe_price_id(self):
        """Test that Stripe resolution prefers price_id over product_id."""
        # Using resolve_product with both product_id and base_plan_id (price_id)
        product = InstalledConfig.catalog().resolve_product(
            vendor_product_id=REPRICED.stores.stripe.product_id,
            store="stripe",
            base_plan_id=REPLACED_PRICE
        )

        assert product is not None
        assert product is InstalledConfig.catalog().get_by_stripe_price_id(REPLACED_PRICE)
        assert product.stripe_product_id == REPRICED.stores.stripe.product_id

    def test_resolve_unknown_product_returns_none(self):
        """Test that unknown products return None."""
        product = InstalledConfig.catalog().get_by_vendor_product_id(
            vendor_product_id="unknown_product_123",
            store="app_store"
        )

        assert product is None

    def test_resolve_invalid_store_returns_none(self):
        """Test that invalid store returns None."""
        product = InstalledConfig.catalog().get_by_vendor_product_id(
            vendor_product_id=BASIC_YEAR.stores.app_store,
            store="invalid_store"
        )

        assert product is None

    def test_bandwidth_products_have_premium_access(self):
        """Test that bandwidth products have premium access level."""
        bandwidth_products = [
            (SMALL_PACKAGE.stores.app_store, PackageID.SMALL),
            (MEDIUM_PACKAGE.stores.app_store, PackageID.MEDIUM),
            (LARGE_PACKAGE.stores.app_store, PackageID.LARGE),
        ]

        for vendor_id, expected_package_id in bandwidth_products:
            product = InstalledConfig.catalog().get_by_vendor_product_id(
                vendor_product_id=vendor_id,
                store="app_store"
            )

            assert product is not None
            assert product.access_level == AccessLevel.PREMIUM
            assert ProductPackage.of(product) == expected_package_id

    def test_same_vendor_id_across_stores_resolves_correctly(self):
        """Test that same vendor_product_id from different stores resolves to same product."""
        # Basic yearly is sold in both the App Store and Google Play
        app_store_product = InstalledConfig.catalog().get_by_vendor_product_id(
            vendor_product_id=BASIC_YEAR.stores.app_store,
            store="app_store"
        )

        play_store_product = InstalledConfig.catalog().get_by_vendor_product_id(
            vendor_product_id=BASIC_YEAR.stores.play_store,
            store="play_store"
        )

        assert app_store_product is not None
        assert play_store_product is not None
        # They should be the same product object (or at least same data)
        assert app_store_product.access_level == play_store_product.access_level
        assert ProductPackage.of(app_store_product) == ProductPackage.of(play_store_product)

    def test_all_products_have_valid_package_ids(self):
        """Test that all products have valid PackageID enum values."""
        for product in InstalledConfig.catalog().products:
            # All products including manual grants should have valid PackageID
            assert isinstance(ProductPackage.of(product), PackageID)

    def test_stripe_products_have_price_ids(self):
        """Test that all products have Stripe price IDs."""
        for product in InstalledConfig.catalog().products:
            assert product.stripe_price_id is not None
            # Manual grants don't have real Stripe price IDs
            if not product.is_manual_grant:
                assert product.stripe_price_id.startswith("price_")

    def test_stripe_products_have_product_ids(self):
        """Test that all products have Stripe product IDs."""
        for product in InstalledConfig.catalog().products:
            assert product.stripe_product_id is not None
            assert product.stripe_product_id.startswith("prod_") or product.is_manual_grant

    def test_adapty_dashboard_grant_premium(self):
        """Test resolving manual Premium grant from Adapty dashboard."""
        product = InstalledConfig.catalog().get_by_vendor_product_id(
            vendor_product_id=DASHBOARD_PREMIUM,
            store="adapty"
        )

        assert product is not None
        assert product.access_level == AccessLevel.PREMIUM
        assert ProductPackage.of(product) == PackageID.RECURRENT_MEDIUM
        assert product.is_manual_grant is True

    def test_adapty_dashboard_grant_basic(self):
        """Test resolving manual Basic grant from Adapty dashboard."""
        product = InstalledConfig.catalog().get_by_vendor_product_id(
            vendor_product_id=BASIC_GRANT.adapty_product_id,
            store="adapty"
        )

        assert product is not None
        assert product.access_level == AccessLevel.BASIC
        assert ProductPackage.of(product) == PackageID.RECCURENT_BASIC
        assert product.is_manual_grant is True

    def test_manual_grants_have_package_ids(self):
        """Test that manual grants have package IDs (they grant packages that expire)."""
        manual_grants = [p for p in InstalledConfig.catalog().products if p.is_manual_grant]

        assert len(manual_grants) == sum(p.stores.adapty is not None for p in Catalogue.products())
        for grant in manual_grants:
            assert ProductPackage.of(grant) is not None
            assert isinstance(ProductPackage.of(grant), PackageID)
            assert grant.adapty_product_id is not None


class TestPackageHandlerIntegration:
    """Test PackageHandler integration with product mapping."""

    def test_resolve_product_app_store(self):
        """Test resolving product through PackageHandler for App Store."""
        product = PackageHandler.resolve_product(
            vendor_product_id=BASIC_MONTH.stores.app_store,
            store="app_store"
        )

        assert product is not None
        assert product.access_level == AccessLevel.BASIC
        assert ProductPackage.of(product) == PackageID.RECCURENT_BASIC

    def test_resolve_product_stripe_with_price_id(self):
        """Test resolving Stripe product using price_id."""
        product = PackageHandler.resolve_product(
            vendor_product_id=BASIC_MONTH.stores.stripe.product_id,
            store="stripe",
            base_plan_id=BASIC_MONTH.stores.stripe.price_id
        )

        assert product is not None
        assert product.access_level == AccessLevel.BASIC
        assert ProductPackage.of(product) == PackageID.RECCURENT_BASIC

    def test_resolve_and_validate(self):
        """Test resolve_and_validate returns both product and package_id."""
        product, package_id = PackageHandler.resolve_and_validate(
            vendor_product_id=PREMIUM_MONTH.stores.app_store,
            store="app_store"
        )

        assert product is not None
        assert product.access_level == AccessLevel.PREMIUM
        assert package_id == PackageID.RECURRENT_MEDIUM

    def test_resolve_manual_grant_returns_package_id(self):
        """Test that manual grants return valid package_id (expires at subscription_expires_at)."""
        product, package_id = PackageHandler.resolve_and_validate(
            vendor_product_id=DASHBOARD_PREMIUM,
            store="adapty"
        )

        assert product is not None
        assert product.access_level == AccessLevel.PREMIUM
        assert product.is_manual_grant is True
        assert package_id == PackageID.RECURRENT_MEDIUM

    def test_resolve_unknown_product_raises_error(self):
        """Test that unknown products raise InvalidPackageError."""
        with pytest.raises(InvalidPackageError) as exc_info:
            PackageHandler.resolve_product(
                vendor_product_id="unknown_product",
                store="app_store"
            )

        assert "Unknown product" in str(exc_info.value.message)
        assert "unknown_product" in str(exc_info.value.message)

    def test_validate_package_id_backward_compatibility(self):
        """Test that validate_package_id still works for backward compatibility."""
        package_id = PackageHandler.validate_package_id(package_code(PackageID.RECURRENT_MEDIUM))
        assert package_id == PackageID.RECURRENT_MEDIUM

    def test_validate_package_id_invalid_raises_error(self):
        """Test that invalid package_id raises error."""
        with pytest.raises(InvalidPackageError):
            PackageHandler.validate_package_id("invalid_package")


class TestEventValidatorProductMapping:
    """Test event validator integration with product mapping."""

    def test_purchase_event_with_valid_product_passes(self):
        """Test that purchase events with valid products pass validation."""
        event = EventModel(
            profile_id='test_profile',
            customer_user_id=str(uuid4()),
            idfv='test_idfv',
            idfa=None,
            advertising_id=None,
            profile_install_datetime=datetime.now(UTC),
            email=None,
            user_agent=None,
            integration_ids=None,
            event_type=AdaptyEventType.NON_SUBSCRIPTION_PURCHASE,
            event_datetime=datetime.now(UTC),
            event_properties=EventProperties(
                profile_event_id='test_event_123',
                profile_id='test_profile',
                store_country='US',
                profile_total_revenue_usd=SMALL_PACKAGE.price_usd,
                environment='sandbox',
                store='app_store',
                vendor_product_id=SMALL_PACKAGE.stores.app_store,
                transaction_id='test_transaction',
                original_transaction_id='test_transaction',
                access_level_id='premium'
            ),
            event_api_version=1,
            attributions={'apple_search_ads': None},
            user_attributes={}
        )

        errors = EventValidator.validate_event(event)
        assert len(errors) == 0

    def test_purchase_event_with_unknown_product_fails(self):
        """Test that purchase events with unknown products fail validation."""
        event = EventModel(
            profile_id='test_profile',
            customer_user_id=str(uuid4()),
            idfv='test_idfv',
            idfa=None,
            advertising_id=None,
            profile_install_datetime=datetime.now(UTC),
            email=None,
            user_agent=None,
            integration_ids=None,
            event_type=AdaptyEventType.NON_SUBSCRIPTION_PURCHASE,
            event_datetime=datetime.now(UTC),
            event_properties=EventProperties(
                profile_event_id='test_event_123',
                profile_id='test_profile',
                store_country='US',
                profile_total_revenue_usd=SMALL_PACKAGE.price_usd,
                environment='sandbox',
                store='app_store',
                vendor_product_id='unknown_product_xyz',
                transaction_id='test_transaction',
                original_transaction_id='test_transaction',
                access_level_id='premium'
            ),
            event_api_version=1,
            attributions={'apple_search_ads': None},
            user_attributes={}
        )

        errors = EventValidator.validate_event(event)
        assert len(errors) > 0
        assert any("Unknown product" in error for error in errors)

    def test_purchase_event_without_store_fails(self):
        """Test that purchase events without store fail validation."""
        event = EventModel(
            profile_id='test_profile',
            customer_user_id=str(uuid4()),
            idfv='test_idfv',
            idfa=None,
            advertising_id=None,
            profile_install_datetime=datetime.now(UTC),
            email=None,
            user_agent=None,
            integration_ids=None,
            event_type=AdaptyEventType.NON_SUBSCRIPTION_PURCHASE,
            event_datetime=datetime.now(UTC),
            event_properties=EventProperties(
                profile_event_id='test_event_123',
                profile_id='test_profile',
                store_country='US',
                profile_total_revenue_usd=SMALL_PACKAGE.price_usd,
                environment='sandbox',
                store='',  # Empty store
                vendor_product_id=SMALL_PACKAGE.stores.app_store,
                transaction_id='test_transaction',
                original_transaction_id='test_transaction',
                access_level_id='premium'
            ),
            event_api_version=1,
            attributions={'apple_search_ads': None},
            user_attributes={}
        )

        errors = EventValidator.validate_event(event)
        assert len(errors) > 0
        assert any("store is required" in error for error in errors)
