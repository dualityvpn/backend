from sdk.usecase import ApplicationError


class TelegramBotException(ApplicationError):
    code = 14000


class UpdateInProgress(TelegramBotException):
    """The same update is being handled by another request right now."""
    status = 503
    code = 14001
    message = "Update is being processed"


class RedeliverUpdate(TelegramBotException):
    """The update was not dealt with for a passing reason; Telegram should deliver it again."""
    status = 503
    code = 14002
    message = "Not dealt with, deliver again"
