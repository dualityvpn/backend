import pytest
from unittest.mock import patch, MagicMock, AsyncMock
from uuid import uuid4
from firebase_admin import messaging

from adapters.notifications.android_adapter import AndroidNotificationsAdapter
from adapters.notifications.models import PushNotification, SilentPushNotification, DevicePlatform, SilentPushEventType


@pytest.fixture
def android_adapter():
    """Fixture for AndroidNotificationsAdapter"""
    return AndroidNotificationsAdapter()


@pytest.fixture
def push_notification():
    """Fixture for PushNotification"""
    return PushNotification(
        account=uuid4(),
        device_id="test_device_token_123",
        title="Test Notification",
        message="This is a test message",
        platform=DevicePlatform.ANDROID
    )


@pytest.fixture
def silent_push_notification():
    """Fixture for SilentPushNotification"""
    return SilentPushNotification(
        device_id="test_device_token_123",
        event_type=SilentPushEventType.ACCOUNT_UPDATED,
        platform=DevicePlatform.ANDROID
    )


@pytest.mark.asyncio
async def test_send_push_notification_success(android_adapter, push_notification):
    """Test successful sending of push notification"""
    with patch('firebase_admin.messaging.send') as mock_send:
        mock_send.return_value = "message_id_123"

        result = await android_adapter.send(push_notification)

        assert result == "message_id_123"
        mock_send.assert_called_once()

        # Verify the message structure
        call_args = mock_send.call_args[0][0]
        assert isinstance(call_args, messaging.Message)
        assert call_args.notification.title == "Test Notification"
        assert call_args.notification.body == "This is a test message"
        assert call_args.token == "test_device_token_123"
        assert call_args.android.priority == 'high'
        assert call_args.android.notification.sound == 'default'


@pytest.mark.asyncio
async def test_send_push_notification_failure(android_adapter, push_notification):
    """Test failure when sending push notification"""
    with patch('firebase_admin.messaging.send') as mock_send:
        mock_send.side_effect = Exception("Firebase error")

        with pytest.raises(Exception) as exc_info:
            await android_adapter.send(push_notification)

        assert "Firebase error" in str(exc_info.value)
        mock_send.assert_called_once()


@pytest.mark.asyncio
async def test_send_silent_push_notification_success(android_adapter, silent_push_notification):
    """Test successful sending of silent push notification"""
    with patch('firebase_admin.messaging.send') as mock_send:
        mock_send.return_value = "silent_message_id_123"

        result = await android_adapter.send_silent(silent_push_notification)

        assert result == "silent_message_id_123"
        mock_send.assert_called_once()

        # Verify the message structure
        call_args = mock_send.call_args[0][0]
        assert isinstance(call_args, messaging.Message)
        assert call_args.data["key"] == "accountUpdated"
        assert call_args.token == "test_device_token_123"
        assert call_args.android.priority == 'high'


@pytest.mark.asyncio
async def test_send_silent_push_notification_failure(android_adapter, silent_push_notification):
    """Test failure when sending silent push notification"""
    with patch('firebase_admin.messaging.send') as mock_send:
        mock_send.side_effect = Exception("FCM error")

        with pytest.raises(Exception) as exc_info:
            await android_adapter.send_silent(silent_push_notification)

        assert "FCM error" in str(exc_info.value)
        mock_send.assert_called_once()


@pytest.mark.asyncio
async def test_send_with_different_event_types(android_adapter):
    """Test sending silent notifications with different event types"""
    event_types = [
        SilentPushEventType.USAGE_SUSPENDED,
        SilentPushEventType.ACCOUNT_UPDATED,
        SilentPushEventType.LIMIT_UPDATED
    ]

    with patch('firebase_admin.messaging.send') as mock_send:
        mock_send.return_value = "message_id"

        for event_type in event_types:
            silent_push = SilentPushNotification(
                device_id="test_token",
                event_type=event_type,
                platform=DevicePlatform.ANDROID
            )

            await android_adapter.send_silent(silent_push)

            # Check the last call
            call_args = mock_send.call_args[0][0]
            assert call_args.data["key"] == event_type.value


def test_android_adapter_initialization():
    """Test AndroidNotificationsAdapter initialization"""
    adapter = AndroidNotificationsAdapter()
    assert adapter is not None


@pytest.mark.asyncio
async def test_send_with_logging(android_adapter, push_notification, caplog):
    """Test that logging works correctly during send operations"""
    import logging
    caplog.set_level(logging.INFO)

    with patch('firebase_admin.messaging.send') as mock_send:
        mock_send.return_value = "message_id_123"

        await android_adapter.send(push_notification)

        assert "Successfully sent push notification to Android device" in caplog.text
        # Account UUID is masked (first 8 chars + "...")
        masked_account = str(push_notification.account)[:8] + "..."
        assert masked_account in caplog.text


@pytest.mark.asyncio
async def test_send_silent_with_logging(android_adapter, silent_push_notification, caplog):
    """Test that logging works correctly during silent send operations"""
    import logging
    caplog.set_level(logging.INFO)

    with patch('firebase_admin.messaging.send') as mock_send:
        mock_send.return_value = "message_id_123"

        await android_adapter.send_silent(silent_push_notification)

        assert "Successfully sent silent push notification to Android device" in caplog.text


@pytest.mark.asyncio
async def test_send_failure_with_logging(android_adapter, push_notification, caplog):
    """Test that error logging works correctly during failed send operations"""
    with patch('firebase_admin.messaging.send') as mock_send:
        mock_send.side_effect = Exception("Test error")

        with pytest.raises(Exception):
            await android_adapter.send(push_notification)

        assert "Failed to send push notification to Android device" in caplog.text
        # Account UUID is masked (first 8 chars + "...")
        masked_account = str(push_notification.account)[:8] + "..."
        assert masked_account in caplog.text
        assert "Test error" in caplog.text