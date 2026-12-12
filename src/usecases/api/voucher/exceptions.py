from sdk.usecase import ApplicationError


class BaseVoucherException(ApplicationError):
    """Base exception of voucher keys"""
    code = 15000


class VoucherKeyNotFound(BaseVoucherException):
    """No key to redeem: unknown, mistyped or revoked (told apart from nothing, so a guess learns nothing)"""
    code = 15001
    status = 404
    message = "Voucher key not found"


class VoucherKeyAlreadyRedeemed(BaseVoucherException):
    """The key was redeemed before"""
    code = 15002
    status = 409
    message = "Voucher key already redeemed"


class UnknownVoucherProduct(BaseVoucherException):
    """The product is not a subscription of the catalogue that a voucher can give"""
    code = 15003
    status = 400
    message = "Not a subscription product of the catalogue"


class VoucherProductGone(BaseVoucherException):
    """The key's product is no longer in the catalogue; the key stays active"""
    code = 15004
    status = 409
    message = "The voucher's product is no longer available"


class VoucherBatchNotFound(BaseVoucherException):
    code = 15005
    status = 404
    message = "Voucher batch not found"


class VoucherKeyGenerationFailed(BaseVoucherException):
    code = 15007
    status = 500
    message = "Failed to generate unique voucher keys"


class VoucherAccountSubscribed(BaseVoucherException):
    """The account holds a subscription (or lifetime access) already; the key is not spent and stays active"""
    code = 15008
    status = 409
    message = "The account already has an active subscription; redeem the key after it ends"


class VoucherBatchOfAnotherPartner(BaseVoucherException):
    """The batch is given to another partner already; it is taken from that one first"""
    code = 15009
    status = 409
    message = "The voucher batch is given to another partner"
