from firebase_admin import messaging
import logging
from .models import PushNotification, SilentPushNotification
from sdk.utils import mask_uuid

logger = logging.getLogger(__name__)


class AndroidNotificationsAdapter:

    def __init__(self):
        pass

    async def send(self, push: PushNotification) -> str:
        """Send push notification to Android device via FCM"""
        try:
            message = messaging.Message(
                notification=messaging.Notification(
                    title=push.title,
                    body=push.message
                ),
                android=messaging.AndroidConfig(
                    priority='high',
                    notification=messaging.AndroidNotification(
                        sound='default',
                        channel_id='default'
                    )
                ),
                token=push.device_id,
            )

            response = messaging.send(message)
            logger.info("Successfully sent push notification to Android device for account %s", mask_uuid(push.account))
            return response

        except Exception as e:
            logger.error("Failed to send push notification to Android device for account %s: %s", mask_uuid(push.account), str(e))
            raise

    async def send_silent(self, push: SilentPushNotification) -> str:
        """Send silent push notification to Android device via FCM

        This sends a data-only message without any notification payload,
        which means it will be delivered silently to the app without showing
        any visible notification to the user. The app must handle this in
        the background via FirebaseMessagingService.
        """
        try:
            message = messaging.Message(
                data={
                    "key": push.event_type.value
                },
                android=messaging.AndroidConfig(
                    priority='high'
                ),
                token=push.device_id,
            )

            response = messaging.send(message)
            logger.info(f"Successfully sent silent push notification to Android device with event: {push.event_type.value}")
            return response

        except Exception as e:
            logger.error(f"Failed to send silent push notification to Android device: {str(e)}")
            raise
