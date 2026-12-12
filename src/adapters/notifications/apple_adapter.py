from aioapns import APNs, NotificationRequest, PushType
from aioapns.common import NotificationResult
from adapters.notifications.models import PushNotification, SilentPushNotification


class AppleNotificationsAdapter(APNs):

    def __init__(
            self,
            key: str,
            key_id: str,
            team_id: str,
            topic: str,
            is_sandbox: bool,
    ):
        super().__init__(
            key=key,
            key_id=key_id,
            team_id=team_id,
            topic=topic,
            use_sandbox=is_sandbox
        )

    async def send(self, push: PushNotification) -> NotificationResult:
        notification: NotificationRequest = NotificationRequest(
            device_token=push.device_id,
            message={
                "aps": {
                    "alert": {
                        "title": push.title,
                        "body": push.message
                    },
                    "sound": "default"
                }
            }
        )
        return await super().send_notification(notification)

    async def send_silent(self, push: SilentPushNotification) -> NotificationResult:
        notification: NotificationRequest = NotificationRequest(
            device_token=push.device_id,
            message={
                "aps": {
                    "content-available": 1
                },
                "data": {
                    "key": push.event_type.value
                }
            },
            push_type=PushType.BACKGROUND
        )
        return await super().send_notification(notification)
