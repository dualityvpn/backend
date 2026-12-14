import pytest
from uuid import UUID, uuid4
from pydantic import ValidationError

from adapters.notifications.models import (
    PushNotification,
    SilentPushNotification,
    DevicePlatform,
    SilentPushEventType
)


class TestPushNotification:
    """Test cases for PushNotification model"""

    def test_push_notification_creation_with_defaults(self):
        """Test creating PushNotification with default platform"""
        account_id = uuid4()
        notification = PushNotification(
            account=account_id,
            device_id="test_device_123",
            title="Test Title",
            message="Test Message"
        )

        assert notification.account == account_id
        assert notification.device_id == "test_device_123"
        assert notification.title == "Test Title"
        assert notification.message == "Test Message"
        assert notification.platform == DevicePlatform.IOS  # Default

    def test_push_notification_creation_android(self):
        """Test creating PushNotification for Android"""
        account_id = uuid4()
        notification = PushNotification(
            account=account_id,
            device_id="android_device_123",
            title="Android Title",
            message="Android Message",
            platform=DevicePlatform.ANDROID
        )

        assert notification.account == account_id
        assert notification.device_id == "android_device_123"
        assert notification.title == "Android Title"
        assert notification.message == "Android Message"
        assert notification.platform == DevicePlatform.ANDROID

    def test_push_notification_creation_ios(self):
        """Test creating PushNotification for iOS explicitly"""
        account_id = uuid4()
        notification = PushNotification(
            account=account_id,
            device_id="ios_device_123",
            title="iOS Title",
            message="iOS Message",
            platform=DevicePlatform.IOS
        )

        assert notification.platform == DevicePlatform.IOS

    def test_push_notification_validation_empty_title(self):
        """Test validation with empty title"""
        account_id = uuid4()
        notification = PushNotification(
            account=account_id,
            device_id="test_device_123",
            title="",
            message="Test Message"
        )

        # Empty string is valid, just checking it doesn't raise
        assert notification.title == ""

    def test_push_notification_validation_empty_message(self):
        """Test validation with empty message"""
        account_id = uuid4()
        notification = PushNotification(
            account=account_id,
            device_id="test_device_123",
            title="Test Title",
            message=""
        )

        # Empty string is valid, just checking it doesn't raise
        assert notification.message == ""

    def test_push_notification_validation_invalid_uuid(self):
        """Test validation with invalid UUID"""
        with pytest.raises(ValidationError):
            PushNotification(
                account="invalid-uuid",
                device_id="test_device_123",
                title="Test Title",
                message="Test Message"
            )

    def test_push_notification_serialization(self):
        """Test PushNotification serialization"""
        account_id = uuid4()
        notification = PushNotification(
            account=account_id,
            device_id="test_device_123",
            title="Test Title",
            message="Test Message",
            platform=DevicePlatform.ANDROID
        )

        data = notification.model_dump(mode="json")
        assert data["account"] == str(account_id)
        assert data["device_id"] == "test_device_123"
        assert data["title"] == "Test Title"
        assert data["message"] == "Test Message"
        assert data["platform"] == "android"

    def test_push_notification_deserialization(self):
        """Test PushNotification deserialization"""
        account_id = uuid4()
        data = {
            "account": str(account_id),
            "device_id": "test_device_123",
            "title": "Test Title",
            "message": "Test Message",
            "platform": "android"
        }

        notification = PushNotification.model_validate(data)
        assert notification.account == account_id
        assert notification.device_id == "test_device_123"
        assert notification.title == "Test Title"
        assert notification.message == "Test Message"
        assert notification.platform == DevicePlatform.ANDROID


class TestSilentPushNotification:
    """Test cases for SilentPushNotification model"""

    def test_silent_push_notification_creation_with_defaults(self):
        """Test creating SilentPushNotification with default platform"""
        notification = SilentPushNotification(
            device_id="test_device_123",
            event_type=SilentPushEventType.ACCOUNT_UPDATED
        )

        assert notification.device_id == "test_device_123"
        assert notification.event_type == SilentPushEventType.ACCOUNT_UPDATED
        assert notification.platform == DevicePlatform.IOS  # Default

    def test_silent_push_notification_creation_android(self):
        """Test creating SilentPushNotification for Android"""
        notification = SilentPushNotification(
            device_id="android_device_123",
            event_type=SilentPushEventType.USAGE_SUSPENDED,
            platform=DevicePlatform.ANDROID
        )

        assert notification.device_id == "android_device_123"
        assert notification.event_type == SilentPushEventType.USAGE_SUSPENDED
        assert notification.platform == DevicePlatform.ANDROID

    def test_silent_push_notification_all_event_types(self):
        """Test all SilentPushEventType values"""
        event_types = [
            SilentPushEventType.USAGE_SUSPENDED,
            SilentPushEventType.ACCOUNT_UPDATED,
            SilentPushEventType.LIMIT_UPDATED
        ]

        for event_type in event_types:
            notification = SilentPushNotification(
                device_id="test_device",
                event_type=event_type
            )
            assert notification.event_type == event_type

    def test_silent_push_notification_serialization(self):
        """Test SilentPushNotification serialization"""
        notification = SilentPushNotification(
            device_id="test_device_123",
            event_type=SilentPushEventType.LIMIT_UPDATED,
            platform=DevicePlatform.ANDROID
        )

        data = notification.model_dump(mode="json")
        assert data["device_id"] == "test_device_123"
        assert data["event_type"] == "limitUpdated"
        assert data["platform"] == "android"

    def test_silent_push_notification_deserialization(self):
        """Test SilentPushNotification deserialization"""
        data = {
            "device_id": "test_device_123",
            "event_type": "accountUpdated",
            "platform": "ios"
        }

        notification = SilentPushNotification.model_validate(data)
        assert notification.device_id == "test_device_123"
        assert notification.event_type == SilentPushEventType.ACCOUNT_UPDATED
        assert notification.platform == DevicePlatform.IOS


class TestEnums:
    """Test cases for enum types"""

    def test_device_platform_values(self):
        """Test DevicePlatform enum values"""
        assert DevicePlatform.IOS.value == "ios"
        assert DevicePlatform.ANDROID.value == "android"

        # Test enum creation from string
        assert DevicePlatform("ios") == DevicePlatform.IOS
        assert DevicePlatform("android") == DevicePlatform.ANDROID

    def test_silent_push_event_type_values(self):
        """Test SilentPushEventType enum values"""
        assert SilentPushEventType.USAGE_SUSPENDED.value == "accountSuspended"
        assert SilentPushEventType.ACCOUNT_UPDATED.value == "accountUpdated"
        assert SilentPushEventType.LIMIT_UPDATED.value == "limitUpdated"

        # Test enum creation from string
        assert SilentPushEventType("accountSuspended") == SilentPushEventType.USAGE_SUSPENDED
        assert SilentPushEventType("accountUpdated") == SilentPushEventType.ACCOUNT_UPDATED
        assert SilentPushEventType("limitUpdated") == SilentPushEventType.LIMIT_UPDATED

    def test_enum_invalid_values(self):
        """Test enum validation with invalid values"""
        with pytest.raises(ValueError):
            DevicePlatform("invalid_platform")

        with pytest.raises(ValueError):
            SilentPushEventType("invalid_event")


class TestBackwardCompatibility:
    """Test backward compatibility with existing code"""

    def test_push_notification_without_platform(self):
        """Test that PushNotification works without platform field (backward compatibility)"""
        account_id = uuid4()

        # Simulate old data structure without platform
        data = {
            "account": str(account_id),
            "device_id": "test_device_123",
            "title": "Test Title",
            "message": "Test Message"
        }

        notification = PushNotification.model_validate(data)
        assert notification.platform == DevicePlatform.IOS  # Should default to iOS

    def test_silent_push_notification_without_platform(self):
        """Test that SilentPushNotification works without platform field (backward compatibility)"""
        # Simulate old data structure without platform
        data = {
            "device_id": "test_device_123",
            "event_type": "accountUpdated"
        }

        notification = SilentPushNotification.model_validate(data)
        assert notification.platform == DevicePlatform.IOS  # Should default to iOS