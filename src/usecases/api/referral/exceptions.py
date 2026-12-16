from sdk.usecase import ApplicationError


class BaseReferralException(ApplicationError):
    """Base exception for referral-related errors"""
    code = 13000


class BaseReferralCodeException(ApplicationError):
    """Base exception for referral code operations"""
    code = 13100


class BaseReferralValidationException(ApplicationError):
    """Base exception for referral validation errors"""
    code = 13200


class BaseReferralProcessingException(ApplicationError):
    """Base exception for referral processing errors"""
    code = 13300


# Referral Code Creation Exceptions
class MaxActiveCodesExceeded(BaseReferralCodeException):
    """Raised when user has reached the maximum number of active referral codes"""
    code = 13101
    status = 400
    
    def __init__(self, active_count: int, max_allowed: int):
        self.message = f"User already has {active_count} active referral codes. Maximum allowed: {max_allowed}"
        super().__init__()


class UniqueCodeGenerationFailed(BaseReferralCodeException):
    """Raised when unable to generate a unique referral code after maximum attempts"""
    code = 13102
    message = "Failed to generate unique referral code after maximum attempts"
    status = 500


class PromoCodeAlreadyExists(BaseReferralCodeException):
    """Raised when attempting to create a promo code that already exists"""
    code = 13103
    status = 400
    
    def __init__(self, code: str):
        self.message = f"Promo code {code} already exists"
        super().__init__()


class PromoCodeHasVoucherForm(BaseReferralCodeException):
    """A promo code in the form of a voucher key: the one code field would redeem it as a key"""
    code = 13104
    status = 400

    def __init__(self, code: str):
        self.message = f"Promo code {code} has the form of a voucher key"
        super().__init__()


# Referral Validation Exceptions
class ReferralCodeRequired(BaseReferralValidationException):
    """Raised when referral code is empty or missing"""
    code = 13201
    message = "Referral code is required"
    status = 400


class InvalidReferralCode(BaseReferralValidationException):
    """Raised when referral code is not found"""
    code = 13202
    message = "Invalid referral code"
    status = 400


class SelfReferralNotAllowed(BaseReferralValidationException):
    """Raised when user attempts to use their own referral code"""
    code = 13203
    message = "Cannot use your own referral code"
    status = 400


class ReferralCodeExpiredOrLimitReached(BaseReferralValidationException):
    """Raised when referral code has expired or reached usage limit"""
    code = 13204
    message = "Referral code has expired or reached usage limit"
    status = 400


class UserAlreadyReferred(BaseReferralValidationException):
    """Raised when user has already been referred by someone"""
    code = 13205
    message = "User has already been referred"
    status = 400


class CampaignAlreadyUsed(BaseReferralValidationException):
    """Raised when user has already used a code from the same campaign"""
    code = 13206
    status = 400
    
    def __init__(self, campaign_id: str):
        self.message = f"User has already used a code from campaign {campaign_id}"
        super().__init__()


class UserNotFound(BaseReferralValidationException):
    """Raised when user not found during referral processing"""
    code = 13209
    message = "User not found"
    status = 404


class NoActiveReferralCode(BaseReferralValidationException):
    """Raised when user has no active referral codes"""
    code = 13207
    status = 400

    def __init__(self, user_id):
        self.message = f"User {user_id} has no active referral codes"
        super().__init__()


class ReferrerUserNotFound(BaseReferralValidationException):
    """Raised when referrer user doesn't exist"""
    code = 13208
    message = "Referrer user not found"
    status = 404


class RewardUnavailableForUnlimitedTraffic(BaseReferralProcessingException):
    """Raised when a traffic reward cannot be claimed because the user has unlimited traffic"""
    code = 13301
    message = "Traffic reward cannot be claimed while unlimited traffic is active"
    status = 400


class RewardUnavailableWhileSubscribed(BaseReferralProcessingException):
    """A premium reward while the account's subscription or lifetime access runs: it stays pending until it ends."""
    code = 13302
    message = "Premium reward cannot be claimed while a subscription is active"
    status = 400
