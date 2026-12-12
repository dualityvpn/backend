from .usecase import GenerateMagicLinkUseCase, VerifyMagicLinkUseCase
from .request import GenerateMagicLinkRequest, VerifyMagicLinkRequest
from .response import GenerateMagicLinkResponse
from .models import MagicLinkTokenData
from .constants import MagicLinkConstants
from usecases.api.auth.login.response import LoginResponse

__all__ = [
    'GenerateMagicLinkUseCase',
    'VerifyMagicLinkUseCase',
    'GenerateMagicLinkRequest',
    'VerifyMagicLinkRequest',
    'GenerateMagicLinkResponse',
    'MagicLinkTokenData',
    'MagicLinkConstants',
    'LoginResponse',
]
