from sdk.usecase import ApplicationError


class BasePartnerException(ApplicationError):
    """Base exception of partners: their binding, wallets and payouts"""
    code = 16000


class NotAPartnerCampaign(BasePartnerException):
    """The campaign id does not start with the catalogue's campaignPrefix"""
    code = 16001
    status = 400
    message = "Not a partner campaign"


class PartnerInviteNotValid(BasePartnerException):
    """No invite with the token, or it was used, or it expired"""
    code = 16002
    status = 410
    message = "Partner invite unknown, used or expired"


class BoundToAnotherCampaign(BasePartnerException):
    """The account, or its Telegram login, is the partner of another campaign"""
    code = 16003
    status = 409
    message = "Account bound to another partner campaign"


class PartnerNotBound(BasePartnerException):
    """The account is no partner"""
    code = 16004
    status = 404
    message = "Not a partner"


class InvalidWallet(BasePartnerException):
    """Not an address for USDC on Polygon (PoS): 0x and 40 hex digits, EIP-55 checksum when mixed-case, not zero"""
    code = 16005
    status = 422
    message = "Not a USDC address on Polygon (PoS)"


class PayoutNotAvailable(BasePartnerException):
    """A payout cannot be requested now: a request is open, no wallet is set or the balance is below the minimum"""
    code = 16006
    status = 409
    message = "Payout not available"


class PayoutNotFound(BasePartnerException):
    code = 16007
    status = 404
    message = "Payout request not found"


class PayoutNotOpen(BasePartnerException):
    """The request was paid or rejected already"""
    code = 16008
    status = 409
    message = "Payout request already decided"


class InvalidTransactionHash(BasePartnerException):
    """Not a Polygon transaction id (0x and 64 hex digits)"""
    code = 16009
    status = 422
    message = "Not a Polygon transaction id"


class BotUsernameMissing(BasePartnerException):
    """TELEGRAM_CUSTOMER_BOT_USERNAME is not set, so no invite link can be made"""
    code = 16010
    status = 503
    message = "TELEGRAM_CUSTOMER_BOT_USERNAME is not set"


class PartnerAccountNotFound(BasePartnerException):
    """No account with the id: it was deleted after the token was issued"""
    code = 16011
    status = 404
    message = "Account not found"


class InvalidDisplayName(BasePartnerException):
    """Not a display name: 2 to 32 letters, digits, spaces and . _ - ', and no address"""
    code = 16012
    status = 422
    message = "Not a display name"


class InvalidLinkName(BasePartnerException):
    """The name of a link is blank or longer than 60 characters"""
    code = 16013
    status = 422
    message = "Not a link name"


class TooManyLinks(BasePartnerException):
    """The partner has the most active links already"""
    code = 16014
    status = 409
    message = "Too many links"


class PartnerLinkNotFound(BasePartnerException):
    """No active link with the slug in the partner's campaign"""
    code = 16015
    status = 404
    message = "Link not found"


class PartnerCampaignNotFound(BasePartnerException):
    """No partner has the campaign: nobody's cabinet would show what is given to it"""
    code = 16017
    status = 404
    message = "No partner with this campaign"


class NoPartnerCode(BasePartnerException):
    """The campaign has no promo code, so a link has no page (an invited campaign without a code)"""
    code = 16016
    status = 409
    message = "The campaign has no code"


class PartnerTermsNotAccepted(BasePartnerException):
    """
    The request does not accept the current Partner Terms (``partners.termsVersion`` of the catalogue): no version,
    or another one. ``data``: ``{"terms_version": <the current version>}``.
    """
    code = 16018
    status = 409
    message = "Accept the current Partner Terms"
