import logging
from sdk.event.exceptions import ObserverAlreadyRegistered, BaseEventEngineError
from ..notifications.send_mail import register_send_mail_event
from ..notifications.send_push import register_send_push_event
from ..notifications.send_telegram import register_send_telegram_event
from ..vpn_management.acknowledge import register_acknowledge_discovered_server_event
from ..vpn_management.reset_user_usage import register_reset_usage_event
from ..adapty.ensure_profile import register_ensure_adapty_profile_event
from ..adapty.follower_attribute import register_sync_follower_attribute_event


def register_event_observers():
    logger = logging.getLogger('observers_registration')
    logger.info("Registering observers...")
    register_func_list = [
        register_send_mail_event,
        register_send_push_event,
        register_send_telegram_event,
        register_acknowledge_discovered_server_event,
        register_reset_usage_event,
        register_ensure_adapty_profile_event,
        register_sync_follower_attribute_event,
    ]

    for f in register_func_list:
        try:
            f()
        except ObserverAlreadyRegistered:
            pass
        except BaseEventEngineError as e:
            logger.critical("Failed to register observer: {} - {}".format(f.__name__, str(e)))
    logger.info("Observers registered")
