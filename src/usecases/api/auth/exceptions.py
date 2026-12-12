from sdk.usecase import ApplicationError


class BaseSignUpException(ApplicationError):
    code = 10100


class BaseLoginException(ApplicationError):
    code = 10200


class BaseLogoutException(ApplicationError):
    code = 10300


class BaseRefreshTokenException(ApplicationError):
    code = 10400


class TermsOfServiceNotAcceptedException(ApplicationError):
    status = 400
    code = 12080


class PrivacyPolicyNotAcceptedException(TermsOfServiceNotAcceptedException):
    status = 400

class BandwidthPolicyNotAcceptedException(TermsOfServiceNotAcceptedException):
    status = 400
