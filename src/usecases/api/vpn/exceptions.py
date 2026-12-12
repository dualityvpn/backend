from sdk.usecase import ApplicationError


class BaseVPNInfoException(ApplicationError):
    code = 11100


class BaseVPNAvailabilityException(ApplicationError):
    code = 11200


class BaseVPNConnectException(ApplicationError):
    code = 11300


# Client Scopes:
class UserMustCompleteChallengeBeforeConnecting(ApplicationError):
    code = 12001
    message = "Check your mailbox to confirm address"


class UserIsSuspended(ApplicationError):
    code = 12002
    message = "Your account is suspended"
    status = 403


class UserLimitExceeded(ApplicationError):
    code = 12003
    message = "You exceeded your traffic limit, consider subscribing."
    status = 400
