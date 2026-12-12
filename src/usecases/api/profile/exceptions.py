from sdk.usecase import ApplicationError


class BaseInviteException(ApplicationError):
    code = 10500


class BasePasswordChangeException(ApplicationError):
    code = 10600


class BaseDeactivateException(ApplicationError):
    code = 10700
