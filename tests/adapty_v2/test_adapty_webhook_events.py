"""Tests for real Adapty webhook events."""
import pytest
from datetime import datetime, UTC
from uuid import uuid4

from adapters.adapty.event import EventModel, AdaptyEventType, EventProperties, IntegrationIds, Attributions
from usecases.api.subscription.adapty_v2.handlers.package_handler import PackageHandler
from duality_config.catalog import InstalledConfig, Store
from model.payment.product_package import ProductPackage
from model.traffic.package import PackageID
from tests.adapty_v2.adapty_fakes import DASHBOARD_PREMIUM, AccessLevel
from tests.fakes.catalog import BASIC_MONTH, BASIC_YEAR, Catalogue, PAYMENT_METHOD_STORE, PREMIUM_MONTH


class TestAdaptyDashboardManualGrant:
    """Test manual grant from Adapty dashboard (the catalogue's premium `adapty` id)."""

    def test_parse_adapty_dashboard_manual_grant_webhook(self):
        """Test parsing a manual Premium grant webhook from Adapty dashboard."""
        # Webhook data from Adapty dashboard manual grant
        event_data = {
            "idfa": "",
            "idfv": "",
            "email": "subscriber@example.com",
            "event_type": "access_level_updated",
            "profile_id": "00000000-0000-4000-8000-000000000001",
            "user_agent": None,
            "attributions": {},
            "advertising_id": "00000000-0000-4000-8000-000000000002",
            "event_datetime": "2025-11-18T20:07:31.727606+0000",
            "integration_ids": {
                "branch_id": None,
                "appsflyer_id": None,
                "pushwoosh_hwid": None,
                "adjust_device_id": None,
                "mixpanel_user_id": None,
                "amplitude_user_id": None,
                "airbridge_device_id": None,
                "amplitude_device_id": None,
                "appmetrica_device_id": None,
                "one_signal_player_id": None,
                "appmetrica_profile_id": None,
                "facebook_anonymous_id": None,
                "firebase_app_instance_id": None,
                "posthog_distinct_user_id": None,
                "one_signal_subscription_id": None,
                "tenjin_analytics_installation_id": None
            },
            "user_attributes": {},
            "customer_user_id": "00000000-0000-4000-8000-000000000003",
            "event_properties": {
                "store": "adapty",
                "currency": "USD",
                "is_active": True,
                "is_refund": False,
                "starts_at": "2025-11-18T20:07:31.714561+0000",
                "profile_id": "00000000-0000-4000-8000-000000000001",
                "renewed_at": "2025-11-18T20:07:31.723048+0000",
                "will_renew": False,
                "environment": "Sandbox",
                "is_lifetime": True,
                "activated_at": "2025-11-18T20:07:31.723048+0000",
                "purchase_date": "2025-11-18T20:07:31.727606+0000",
                "store_country": "GE",
                "event_datetime": "2025-11-18T20:07:31.727606+0000",
                "transaction_id": "00000000-0000-4000-8000-000000000004",
                "access_level_id": "premium",
                "profile_event_id": "00000000-0000-4000-8000-000000000005",
                "vendor_product_id": DASHBOARD_PREMIUM,
                "is_in_grace_period": False,
                "original_purchase_date": "2025-11-18T20:07:31.727606+0000",
                "original_transaction_id": "00000000-0000-4000-8000-000000000004",
                "profile_has_access_level": True,
                "profile_total_revenue_usd": 10.0
            },
            "event_api_version": 1,
            "profile_install_datetime": "2025-10-31T07:04:24.597786+0000",
            "profiles_sharing_access_level": None
        }

        # Parse the event
        event = EventModel(**event_data)

        # Validate basic event structure
        assert event.event_type == AdaptyEventType.ACCESS_LEVEL_UPDATED
        assert event.customer_user_id == "00000000-0000-4000-8000-000000000003"
        assert event.email == "subscriber@example.com"

        # Validate event properties
        assert event.event_properties.store == "adapty"
        assert event.event_properties.vendor_product_id == DASHBOARD_PREMIUM
        assert event.event_properties.access_level_id == "premium"
        assert event.event_properties.is_lifetime is True
        assert event.event_properties.is_active is True
        assert event.event_properties.profile_event_id == "00000000-0000-4000-8000-000000000005"

    def test_resolve_adapty_dashboard_grant_premium(self):
        """Test resolving the dashboard grant to the Premium package."""
        product = InstalledConfig.catalog().get_by_vendor_product_id(
            vendor_product_id=DASHBOARD_PREMIUM,
            store="adapty"
        )

        assert product is not None
        assert product.access_level == AccessLevel.PREMIUM
        assert ProductPackage.of(product) == PackageID.RECURRENT_MEDIUM
        assert product.is_manual_grant is True

    def test_resolve_adapty_dashboard_grant_via_handler(self):
        """Test resolving the dashboard grant through PackageHandler."""
        product, package_id = PackageHandler.resolve_and_validate(
            vendor_product_id=DASHBOARD_PREMIUM,
            store="adapty"
        )

        assert product is not None
        assert product.is_manual_grant is True
        assert product.access_level == AccessLevel.PREMIUM
        assert package_id == PackageID.RECURRENT_MEDIUM

    def test_manual_grant_is_lifetime(self):
        """Test that manual grants have is_lifetime flag set to True."""
        event_data = {
            "idfa": "",
            "idfv": "",
            "email": "test@example.com",
            "event_type": "access_level_updated",
            "profile_id": "test_profile_id",
            "user_agent": None,
            "attributions": {},
            "advertising_id": "test_ad_id",
            "event_datetime": "2025-11-18T20:07:31.727606+0000",
            "integration_ids": {},
            "user_attributes": {},
            "customer_user_id": str(uuid4()),
            "event_properties": {
                "store": "adapty",
                "profile_id": "test_profile_id",
                "environment": "Sandbox",
                "is_lifetime": True,
                "access_level_id": "premium",
                "profile_event_id": "test_event_123",
                "vendor_product_id": DASHBOARD_PREMIUM,
                "transaction_id": "test_transaction",
                "original_transaction_id": "test_transaction",
                "profile_total_revenue_usd": 0.0
            },
            "event_api_version": 1,
            "profile_install_datetime": "2025-10-31T07:04:24.597786+0000",
            "profiles_sharing_access_level": None
        }

        event = EventModel(**event_data)

        # Verify is_lifetime is True for manual grants
        assert event.event_properties.is_lifetime is True
        assert event.event_properties.vendor_product_id == DASHBOARD_PREMIUM
        assert event.event_properties.access_level_id == "premium"


class TestPlayStoreSubscription:
    """Test regular Play Store subscription event."""

    def test_parse_play_store_subscription_webhook(self):
        """Test parsing a Play Store subscription webhook."""
        event_data = {
            "idfa": "",
            "idfv": "",
            "email": "subscriber@example.com",
            "event_type": "access_level_updated",
            "profile_id": "00000000-0000-4000-8000-000000000001",
            "user_agent": "Mozilla/5.0 (Linux; Android 13; SM-G780G Build/TP1A.220624.014; wv) AppleWebKit/537.36 (KHTML, like Gecko) Version/4.0 Chrome/141.0.7390.122 Mobile Safari/537.36",
            "attributions": {},
            "advertising_id": "00000000-0000-4000-8000-000000000002",
            "event_datetime": "2025-11-05T13:19:32.568646+0000",
            "integration_ids": {
                "branch_id": None,
                "appsflyer_id": None,
                "pushwoosh_hwid": None,
                "adjust_device_id": None,
                "mixpanel_user_id": None,
                "amplitude_user_id": None,
                "airbridge_device_id": None,
                "amplitude_device_id": None,
                "appmetrica_device_id": None,
                "one_signal_player_id": None,
                "appmetrica_profile_id": None,
                "facebook_anonymous_id": None,
                "firebase_app_instance_id": None,
                "posthog_distinct_user_id": None,
                "one_signal_subscription_id": None,
                "tenjin_analytics_installation_id": None
            },
            "user_attributes": {},
            "customer_user_id": "00000000-0000-4000-8000-000000000003",
            "event_properties": {
                "store": "play_store",
                "currency": "USD",
                "is_active": True,
                "is_refund": False,
                "expires_at": "2025-12-05T13:15:58.850000+0000",
                "profile_id": "00000000-0000-4000-8000-000000000001",
                "renewed_at": "2025-11-05T13:16:01.644000+0000",
                "will_renew": False,
                "cohort_name": "All Users",
                "environment": "Sandbox",
                "is_lifetime": False,
                "activated_at": "2025-11-05T13:16:01.644000+0000",
                "base_plan_id": Catalogue.play_base_plan_id(BASIC_MONTH),
                "developer_id": "Basic",
                "paywall_name": "Basic",
                "variation_id": "00000000-0000-4000-8000-000000000006",
                "purchase_date": "2025-11-05T13:16:01.644000+0000",
                "store_country": "GE",
                "event_datetime": "2025-11-05T13:19:32.568646+0000",
                "transaction_id": "GPA.0000-0000-0000-00001",
                "access_level_id": "basic",
                "paywall_revision": "1",
                "profile_event_id": "00000000-0000-4000-8000-000000000007",
                "vendor_product_id": BASIC_MONTH.stores.play_store,
                "is_in_grace_period": False,
                "cancellation_reason": "voluntarily_cancelled",
                "original_purchase_date": "2025-11-05T13:16:01.644000+0000",
                "original_transaction_id": "GPA.0000-0000-0000-00001",
                "subscription_expires_at": "2025-12-05T13:15:58.850000+0000",
                "profile_has_access_level": True,
                "profile_total_revenue_usd": 10.0
            },
            "event_api_version": 1,
            "profile_install_datetime": "2025-10-31T07:04:24.597786+0000",
            "play_store_purchase_token": {
                "product_id": BASIC_MONTH.stores.play_store,
                "purchase_token": "aaaaaaaaaaaaaaaaaaaaaaaa.AO-J1Oxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx",
                "is_subscription": True
            },
            "profiles_sharing_access_level": None
        }

        # Parse the event
        event = EventModel(**event_data)

        # Validate basic event structure
        assert event.event_type == AdaptyEventType.ACCESS_LEVEL_UPDATED
        assert event.customer_user_id == "00000000-0000-4000-8000-000000000003"
        assert event.email == "subscriber@example.com"
        assert event.user_agent is not None

        # Validate event properties
        assert event.event_properties.store == "play_store"
        assert event.event_properties.vendor_product_id == BASIC_MONTH.stores.play_store
        assert event.event_properties.access_level_id == "basic"
        assert event.event_properties.base_plan_id == Catalogue.play_base_plan_id(BASIC_MONTH)
        assert event.event_properties.is_lifetime is False
        assert event.event_properties.is_active is True
        assert event.event_properties.subscription_expires_at is not None
        assert event.event_properties.profile_event_id == "00000000-0000-4000-8000-000000000007"
        assert event.event_properties.cancellation_reason == "voluntarily_cancelled"
        assert event.event_properties.will_renew is False

    def test_resolve_play_store_basic_subscription(self):
        """Test resolving Play Store basic subscription product."""
        product = InstalledConfig.catalog().get_by_vendor_product_id(
            vendor_product_id=BASIC_MONTH.stores.play_store,
            store="play_store"
        )

        assert product is not None
        assert product.access_level == AccessLevel.BASIC
        assert ProductPackage.of(product) == PackageID.RECCURENT_BASIC
        assert product.is_manual_grant is False

    def test_resolve_play_store_product_via_handler(self):
        """Test resolving Play Store product through PackageHandler."""
        product, package_id = PackageHandler.resolve_and_validate(
            vendor_product_id=BASIC_MONTH.stores.play_store,
            store="play_store",
            base_plan_id=Catalogue.play_base_plan_id(BASIC_MONTH)
        )

        assert product is not None
        assert product.is_manual_grant is False
        assert product.access_level == AccessLevel.BASIC
        assert package_id == PackageID.RECCURENT_BASIC

    def test_play_store_subscription_has_expiration(self):
        """Test that Play Store subscriptions have expiration date."""
        event_data = {
            "idfa": "",
            "idfv": "",
            "email": "test@example.com",
            "event_type": "access_level_updated",
            "profile_id": "test_profile_id",
            "user_agent": "test_user_agent",
            "attributions": {},
            "advertising_id": "test_ad_id",
            "event_datetime": "2025-11-05T13:19:32.568646+0000",
            "integration_ids": {},
            "user_attributes": {},
            "customer_user_id": str(uuid4()),
            "event_properties": {
                "store": "play_store",
                "profile_id": "test_profile_id",
                "environment": "Sandbox",
                "is_lifetime": False,
                "access_level_id": "basic",
                "profile_event_id": "test_event_456",
                "vendor_product_id": BASIC_MONTH.stores.play_store,
                "base_plan_id": Catalogue.play_base_plan_id(BASIC_MONTH),
                "transaction_id": "test_transaction",
                "original_transaction_id": "test_transaction",
                "subscription_expires_at": "2025-12-05T13:15:58.850000+0000",
                "profile_total_revenue_usd": 0.0
            },
            "event_api_version": 1,
            "profile_install_datetime": "2025-10-31T07:04:24.597786+0000",
            "profiles_sharing_access_level": None
        }

        event = EventModel(**event_data)

        # Verify subscription has expiration
        assert event.event_properties.is_lifetime is False
        assert event.event_properties.subscription_expires_at is not None
        assert event.event_properties.vendor_product_id == BASIC_MONTH.stores.play_store
        assert event.event_properties.base_plan_id == Catalogue.play_base_plan_id(BASIC_MONTH)


class TestPaymentMethodSubscription:
    """Webhooks of a subscription paid with a payment method (its custom store)."""

    def test_parse_payment_method_subscription_webhook(self):
        """Test parsing the webhook of a subscription paid with a payment method."""
        event_data = {
            "idfa": "",
            "idfv": "",
            "email": "customer@example.com",
            "event_type": "access_level_updated",
            "profile_id": "00000000-0000-4000-8000-000000000008",
            "user_agent": None,
            "attributions": {},
            "advertising_id": "00000000-0000-4000-8000-000000000009",
            "event_datetime": "2025-11-19T13:12:28.166131+0000",
            "integration_ids": {
                "branch_id": None,
                "appsflyer_id": None,
                "pushwoosh_hwid": None,
                "adjust_device_id": None,
                "mixpanel_user_id": None,
                "amplitude_user_id": None,
                "airbridge_device_id": None,
                "amplitude_device_id": None,
                "appmetrica_device_id": None,
                "one_signal_player_id": None,
                "appmetrica_profile_id": None,
                "facebook_anonymous_id": None,
                "firebase_app_instance_id": None,
                "posthog_distinct_user_id": None,
                "one_signal_subscription_id": None,
                "tenjin_analytics_installation_id": None
            },
            "user_attributes": {},
            "customer_user_id": "00000000-0000-4000-8000-000000000010",
            "event_properties": {
                "store": PAYMENT_METHOD_STORE,
                "currency": "USD",
                "is_active": True,
                "is_refund": False,
                "expires_at": "2025-12-19T13:12:26.491778+0000",
                "profile_id": "00000000-0000-4000-8000-000000000008",
                "renewed_at": "2025-11-19T13:12:26.491778+0000",
                "will_renew": False,
                "environment": "Sandbox",
                "is_lifetime": False,
                "activated_at": "2025-11-19T13:12:26.491778+0000",
                "purchase_date": "2025-11-19T13:12:26.491778+0000",
                "store_country": "US",
                "event_datetime": "2025-11-19T13:12:28.166131+0000",
                "transaction_id": "promo_00000001_1700000000",
                "access_level_id": "premium",
                "profile_event_id": "00000000-0000-4000-8000-000000000011",
                "vendor_product_id": PREMIUM_MONTH.stores.custom_store,
                "is_in_grace_period": False,
                "original_purchase_date": "2025-11-19T13:12:26.491778+0000",
                "original_transaction_id": "promo_00000001_1700000000",
                "subscription_expires_at": "2025-12-19T13:12:26.491778+0000",
                "profile_has_access_level": True,
                "profile_total_revenue_usd": PREMIUM_MONTH.price_usd
            },
            "event_api_version": 1,
            "profile_install_datetime": "2025-10-06T15:18:34.552507+0000",
            "profiles_sharing_access_level": None
        }

        # Parse the webhook
        event = EventModel(**event_data)

        # Verify basic parsing
        assert event.customer_user_id == "00000000-0000-4000-8000-000000000010"
        assert event.profile_id == "00000000-0000-4000-8000-000000000008"
        assert event.email == "customer@example.com"
        assert event.event_type == AdaptyEventType.ACCESS_LEVEL_UPDATED

        # Verify event properties
        assert event.event_properties.store == PAYMENT_METHOD_STORE
        assert event.event_properties.vendor_product_id == PREMIUM_MONTH.stores.custom_store
        assert event.event_properties.access_level_id == "premium"
        assert event.event_properties.is_lifetime is False
        assert event.event_properties.subscription_expires_at is not None

    def test_custom_store_product_id_works_with_other_stores(self):
        """Test that the product id of a custom-store webhook works with recognized stores."""
        # The custom store product id should work with app_store and play_store
        app_store_product = InstalledConfig.catalog().get_by_vendor_product_id(
            vendor_product_id=PREMIUM_MONTH.stores.custom_store,
            store="app_store"
        )

        play_store_product = InstalledConfig.catalog().get_by_vendor_product_id(
            vendor_product_id=PREMIUM_MONTH.stores.custom_store,
            store="play_store"
        )

        # Both should resolve to the same Premium 1-month product
        assert app_store_product is not None
        assert play_store_product is not None
        assert app_store_product.access_level == AccessLevel.PREMIUM
        assert play_store_product.access_level == AccessLevel.PREMIUM
        assert ProductPackage.of(app_store_product) == PackageID.RECURRENT_MEDIUM


class TestStoreComparison:
    """Compare Adapty dashboard manual grants vs regular store subscriptions."""

    def test_manual_grant_vs_regular_subscription_differences(self):
        """Test key differences between manual grants and regular subscriptions."""
        # Manual grant from Adapty dashboard
        manual_grant_product = InstalledConfig.catalog().get_by_vendor_product_id(
            vendor_product_id=DASHBOARD_PREMIUM,
            store="adapty"
        )

        # Regular Play Store subscription
        play_store_product = InstalledConfig.catalog().get_by_vendor_product_id(
            vendor_product_id=BASIC_MONTH.stores.play_store,
            store="play_store"
        )

        # Both should exist
        assert manual_grant_product is not None
        assert play_store_product is not None

        # Manual grant is marked as such
        assert manual_grant_product.is_manual_grant is True
        assert play_store_product.is_manual_grant is False

        # Both should have valid package IDs
        assert ProductPackage.of(manual_grant_product) is not None
        assert ProductPackage.of(play_store_product) is not None

        # Different access levels
        assert manual_grant_product.access_level == AccessLevel.PREMIUM
        assert play_store_product.access_level == AccessLevel.BASIC

        # Different stores
        assert manual_grant_product.adapty_product_id == DASHBOARD_PREMIUM
        assert play_store_product.adapty_product_id is None

    def test_all_stores_supported(self):
        """Test that all store types are properly supported."""
        stores_to_test = [
            (BASIC_YEAR.stores.app_store, "app_store", AccessLevel.BASIC),
            (BASIC_MONTH.stores.play_store, "play_store", AccessLevel.BASIC),
            (BASIC_YEAR.stores.stripe.product_id, "stripe", AccessLevel.BASIC),
            (DASHBOARD_PREMIUM, "adapty", AccessLevel.PREMIUM),
        ]

        for vendor_id, store, expected_access_level in stores_to_test:
            product = InstalledConfig.catalog().get_by_vendor_product_id(
                vendor_product_id=vendor_id,
                store=store
            )

            assert product is not None, f"Failed to resolve {vendor_id} from {store}"
            assert product.access_level == expected_access_level
            assert ProductPackage.of(product) is not None
