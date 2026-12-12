from sdk.usecase import ApplicationError


class AioredlockError(ApplicationError):
    """
    Base exception for aioredlock
    """
    code = 4000
    message = "Unable to proceed, resource is locked, try again later"


class LockError(AioredlockError):
    """
    Error in acquiring or releasing the lock
    """


class LockAcquiringError(LockError):
    """
    Error in acquiring the lock during normal operation
    """


class LockNotOwnedError(LockError):
    """
    Error in acquiring the lock during normal operation
    """
