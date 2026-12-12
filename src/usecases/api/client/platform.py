from enum import Enum


class Platform(Enum):
    """What a client names itself in the /v1/client requests; an unknown name is refused with 422."""

    IOS = "ios"
    MAC = "mac"
    ANDROID = "android"
    OCULUS = "oculus"
    WINDOWS = "windows"
    ROUTER = "router"
