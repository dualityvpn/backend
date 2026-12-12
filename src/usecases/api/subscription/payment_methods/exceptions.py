from sdk.usecase import ApplicationError


class BasePaymentMethodException(ApplicationError):
    """Base exception of the payment methods outside the stores and Stripe"""
    code = 17000


class PaymentMethodNotSold(BasePaymentMethodException):
    """The catalogue has no such method, or the method has no price for the product"""
    code = 17001
    status = 404
    message = "The product is not sold with this payment method"


class PaymentMethodUnavailable(BasePaymentMethodException):
    """No provider takes the method's payments yet"""
    code = 17002
    status = 503
    message = "This payment method is temporarily unavailable"


class PaymentCallbackNotTaken(BasePaymentMethodException):
    """No provider takes the method's payments, so none reads its callbacks"""
    code = 17003
    status = 404
    message = "No provider takes this payment method"


class PaymentCallbackRefused(BasePaymentMethodException):
    """A provider refused a callback: it is not the provider's, or it cannot be read"""
    code = 17004
    status = 401
    message = "The callback is refused"


class ExternalPaymentUnknown(BasePaymentMethodException):
    """A callback names a payment of the method we did not make (or not yet: the provider repeats it)"""
    code = 17005
    status = 404
    message = "No such payment"


class ExternalPaymentMismatch(BasePaymentMethodException):
    """A callback says about a payment what does not match our record of it; an operator looks at it"""
    code = 17006
    status = 409
    message = "The callback does not match the payment"


class ExternalPaymentNotRegistered(BasePaymentMethodException):
    """What a callback says could not be registered in Adapty yet (a period, a refund); the provider repeats it"""
    code = 17007
    status = 503
    message = "The payment could not be registered yet"
