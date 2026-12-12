"""Every referral and voucher error has its own code: a client tells refusals apart by it."""
import inspect

from sdk.usecase import ApplicationError
from usecases.api.referral import exceptions as referral_exceptions
from usecases.api.voucher import exceptions as voucher_exceptions


def concrete_errors(module) -> dict[str, int]:
    """The error classes a module raises (not its bases), by name, with their codes."""
    return {name: error.code for name, error in inspect.getmembers(module, inspect.isclass)
            if issubclass(error, ApplicationError) and error.__module__ == module.__name__
            and not name.startswith("Base")}


def test_no_two_errors_share_a_code():
    codes = concrete_errors(referral_exceptions) | concrete_errors(voucher_exceptions)
    shared = {code for code in codes.values() if list(codes.values()).count(code) > 1}
    assert {name: code for name, code in codes.items() if code in shared} == {}
