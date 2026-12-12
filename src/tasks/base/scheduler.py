from sdk.event import EventManager

_MANAGER = None


def get_manager() -> EventManager:
    global _MANAGER
    if _MANAGER:
        return _MANAGER
    em: EventManager = EventManager()
    _MANAGER = em
    return get_manager()
