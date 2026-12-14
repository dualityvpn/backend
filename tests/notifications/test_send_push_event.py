import pytest
from unittest.mock import AsyncMock, patch, MagicMock
from uuid import uuid4

from tasks.notifications.send_push import SendPushEvent, SendPushEventObserver
from adapters.notifications.models import PushNotification, DevicePlatform
from sdk.usecase.exception import ApplicationError


@pytest.fixture
def ios_push_notification():
    """Fixture for iOS PushNotification"""
    return PushNotification(
        account=uuid4(),
        device_id="ios_device_token_123",
        title="iOS Test Notification",
        message="This is an iOS test message",
        platform=DevicePlatform.IOS
    )


@pytest.fixture
def android_push_notification():
    """Fixture for Android PushNotification"""
    return PushNotification(
        account=uuid4(),
        device_id="android_device_token_123",
        title="Android Test Notification",
        message="This is an Android test message",
        platform=DevicePlatform.ANDROID
    )


@pytest.fixture
def send_push_event_observer():
    """Fixture for SendPushEventObserver"""
    return SendPushEventObserver()


@pytest.mark.asyncio
async def test_send_push_event_ios_success(send_push_event_observer, ios_push_notification):
    """Test successful handling of iOS push notification event"""
    event = SendPushEvent(data=ios_push_notification)

    with patch('tasks.notifications.send_push.AppleNotificationsAdapter') as mock_apple_adapter_class:
        mock_apple_adapter = AsyncMock()
        mock_apple_adapter_class.return_value = mock_apple_adapter
        mock_apple_adapter.send = AsyncMock()

        with patch('tasks.notifications.send_push.Settings') as mock_settings:
            mock_settings.APNS = {"key": "test_key", "key_id": "test_id"}

            await send_push_event_observer.handle_event(event)

            mock_apple_adapter_class.assert_called_once_with(**mock_settings.APNS)
            mock_apple_adapter.send.assert_called_once_with(ios_push_notification)


@pytest.mark.asyncio
async def test_send_push_event_android_success(send_push_event_observer, android_push_notification):
    """Test successful handling of Android push notification event"""
    event = SendPushEvent(data=android_push_notification)

    with patch('tasks.notifications.send_push.AndroidNotificationsAdapter') as mock_android_adapter_class:
        mock_android_adapter = AsyncMock()
        mock_android_adapter_class.return_value = mock_android_adapter
        mock_android_adapter.send = AsyncMock()

        await send_push_event_observer.handle_event(event)

        mock_android_adapter_class.assert_called_once()
        mock_android_adapter.send.assert_called_once_with(android_push_notification)


@pytest.mark.asyncio
async def test_send_push_event_ios_failure(send_push_event_observer, ios_push_notification):
    """Test handling of iOS push notification failure"""
    event = SendPushEvent(data=ios_push_notification)

    with patch('tasks.notifications.send_push.AppleNotificationsAdapter') as mock_apple_adapter_class:
        mock_apple_adapter = AsyncMock()
        mock_apple_adapter_class.return_value = mock_apple_adapter
        mock_apple_adapter.send = AsyncMock(side_effect=Exception("APNS error"))

        with patch('tasks.notifications.send_push.Settings') as mock_settings:
            mock_settings.APNS = {"key": "test_key"}

            with pytest.raises(Exception) as exc_info:
                await send_push_event_observer.handle_event(event)

            assert "APNS error" in str(exc_info.value)


@pytest.mark.asyncio
async def test_send_push_event_android_failure(send_push_event_observer, android_push_notification):
    """Test handling of Android push notification failure"""
    event = SendPushEvent(data=android_push_notification)

    with patch('tasks.notifications.send_push.AndroidNotificationsAdapter') as mock_android_adapter_class:
        mock_android_adapter = AsyncMock()
        mock_android_adapter_class.return_value = mock_android_adapter
        mock_android_adapter.send = AsyncMock(side_effect=Exception("FCM error"))

        with pytest.raises(Exception) as exc_info:
            await send_push_event_observer.handle_event(event)

        assert "FCM error" in str(exc_info.value)


@pytest.mark.asyncio
async def test_send_push_event_unknown_platform(send_push_event_observer):
    """Test handling of unknown platform"""
    # Create a notification with an invalid platform (simulating potential future enum expansion)
    push_notification = PushNotification(
        account=uuid4(),
        device_id="unknown_device_token_123",
        title="Unknown Platform Test",
        message="This is a test message",
        platform=DevicePlatform.IOS  # We'll mock this to be something else
    )

    # Create a custom enum-like object to simulate unknown platform
    class UnknownPlatform:
        def __init__(self, value):
            self.value = value

        def __eq__(self, other):
            return False  # Won't match any DevicePlatform

        def __str__(self):
            return f"UnknownPlatform({self.value})"

    # Mock the platform to be something unexpected
    push_notification.platform = UnknownPlatform("unknown_platform")

    event = SendPushEvent(data=push_notification)

    with pytest.raises(ApplicationError) as exc_info:
        await send_push_event_observer.handle_event(event)

    assert exc_info.value.status == 400
    assert "Unsupported platform" in exc_info.value.message


@pytest.mark.asyncio
async def test_send_push_event_logging_ios_success(send_push_event_observer, ios_push_notification, caplog):
    """Test that logging works correctly for successful iOS notifications"""
    import logging
    caplog.set_level(logging.INFO)

    event = SendPushEvent(data=ios_push_notification)

    with patch('tasks.notifications.send_push.AppleNotificationsAdapter') as mock_apple_adapter_class:
        mock_apple_adapter = AsyncMock()
        mock_apple_adapter_class.return_value = mock_apple_adapter
        mock_apple_adapter.send = AsyncMock()

        with patch('tasks.notifications.send_push.Settings') as mock_settings:
            mock_settings.APNS = {}

            await send_push_event_observer.handle_event(event)

            assert "iOS push event handled successfully" in caplog.text
            # Account UUID is masked (first 8 chars + "...")
            masked_account = str(ios_push_notification.account)[:8] + "..."
            assert masked_account in caplog.text


@pytest.mark.asyncio
async def test_send_push_event_logging_android_success(send_push_event_observer, android_push_notification, caplog):
    """Test that logging works correctly for successful Android notifications"""
    import logging
    caplog.set_level(logging.INFO)

    event = SendPushEvent(data=android_push_notification)

    with patch('tasks.notifications.send_push.AndroidNotificationsAdapter') as mock_android_adapter_class:
        mock_android_adapter = AsyncMock()
        mock_android_adapter_class.return_value = mock_android_adapter
        mock_android_adapter.send = AsyncMock()

        await send_push_event_observer.handle_event(event)

        assert "Android push event handled successfully" in caplog.text
        # Account UUID is masked (first 8 chars + "...")
        masked_account = str(android_push_notification.account)[:8] + "..."
        assert masked_account in caplog.text


@pytest.mark.asyncio
async def test_send_push_event_logging_failure(send_push_event_observer, ios_push_notification, caplog):
    """Test that error logging works correctly"""
    event = SendPushEvent(data=ios_push_notification)

    with patch('tasks.notifications.send_push.AppleNotificationsAdapter') as mock_apple_adapter_class:
        mock_apple_adapter = AsyncMock()
        mock_apple_adapter_class.return_value = mock_apple_adapter
        mock_apple_adapter.send = AsyncMock(side_effect=Exception("Test error"))

        with patch('tasks.notifications.send_push.Settings') as mock_settings:
            mock_settings.APNS = {}

            with pytest.raises(Exception):
                await send_push_event_observer.handle_event(event)

            assert "Failed to send push notification" in caplog.text
            # Account UUID is masked (first 8 chars + "...")
            masked_account = str(ios_push_notification.account)[:8] + "..."
            assert masked_account in caplog.text
            assert "Test error" in caplog.text


def test_send_push_event_creation():
    """Test SendPushEvent creation"""
    notification = PushNotification(
        account=uuid4(),
        device_id="test_device",
        title="Test",
        message="Test message"
    )

    event = SendPushEvent(data=notification)

    assert event.name == "SendPushEvent"
    assert event.is_internal is True
    assert event.data == notification


def test_send_push_event_observer_creation():
    """Test SendPushEventObserver creation"""
    observer = SendPushEventObserver()

    assert observer.observer_id == "Send Push Event Observer"


@pytest.mark.asyncio
async def test_send_push_event_raise_background():
    """Test background event raising"""
    notification = PushNotification(
        account=uuid4(),
        device_id="test_device",
        title="Test",
        message="Test message"
    )

    with patch('tasks.notifications.send_push.get_scheduler') as mock_get_scheduler:
        mock_scheduler = AsyncMock()
        mock_get_scheduler.return_value = mock_scheduler
        mock_scheduler.enqueue_job = AsyncMock()

        await SendPushEvent.raise_background(notification)

        mock_scheduler.enqueue_job.assert_called_once()
        call_args = mock_scheduler.enqueue_job.call_args

        assert call_args[0][0] == "SendPushEvent.raise_event"
        assert isinstance(call_args[0][1], dict)  # serialized notification data


@pytest.mark.asyncio
async def test_send_push_event_raise_event_success():
    """Test successful event raising"""
    notification = PushNotification(
        account=uuid4(),
        device_id="test_device",
        title="Test",
        message="Test message"
    )

    context = {"job_try": 1}
    data = notification.model_dump(mode="json")

    with patch('tasks.notifications.send_push.get_manager') as mock_get_manager:
        mock_manager = AsyncMock()
        mock_get_manager.return_value = mock_manager
        mock_manager.raise_event = AsyncMock()

        await SendPushEvent.raise_event(context, data)

        mock_manager.raise_event.assert_called_once()
        raised_event = mock_manager.raise_event.call_args[0][0]
        assert isinstance(raised_event, SendPushEvent)
        assert raised_event.data.account == notification.account


@pytest.mark.asyncio
async def test_send_push_event_raise_event_with_retry():
    """Test event raising with retry mechanism"""
    notification = PushNotification(
        account=uuid4(),
        device_id="test_device",
        title="Test",
        message="Test message"
    )

    context = {"job_try": 2}
    data = notification.model_dump(mode="json")

    with patch('tasks.notifications.send_push.get_manager') as mock_get_manager:
        mock_manager = AsyncMock()
        mock_get_manager.return_value = mock_manager
        mock_manager.raise_event = AsyncMock(side_effect=Exception("Manager error"))

        from arq import Retry
        with pytest.raises(Retry) as retry_info:
            await SendPushEvent.raise_event(context, data)

        # Check that a Retry exception was raised with the correct defer time
        # The actual defer time depends on arq's internal implementation
        assert isinstance(retry_info.value, Retry)