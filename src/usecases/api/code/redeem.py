"""An account redeems a code typed in the one field the apps have: the kind whose form it has redeems it."""
from typing import Self

from sdk.usecase import BaseUseCase
from sdk.usecase.use_case import BaseUseCaseResponse

from .kinds import RedeemableCode, code_kinds, fallback_code_kind
from .models import RedeemCodeRequest, RedeemCodeResponse


class RedeemCodeUseCase(BaseUseCase):
    """
    Picks the kind of a typed code by its form, without a lookup, and lets that kind redeem it with its
    own use case: what it answers, a refusal too, is the answer.
    """

    def __init__(self, kinds: tuple[RedeemableCode, ...] | None = None, fallback: RedeemableCode | None = None):
        """
        Args:
            kinds: the kinds with a form of their own, asked in order; ``code_kinds()`` by default
            fallback: the kind of a code none of them claims; ``fallback_code_kind()`` by default
        """
        self.kinds: tuple[RedeemableCode, ...] = kinds if kinds is not None else code_kinds()
        self.fallback: RedeemableCode = fallback or fallback_code_kind()

    def kind_of(self, typed: str) -> RedeemableCode:
        """The kind ``typed`` is redeemed as."""
        return next((kind for kind in self.kinds if kind.claims(typed)), self.fallback)

    async def __execute__(self: Self, request: RedeemCodeRequest) -> BaseUseCaseResponse[RedeemCodeResponse]:
        redeemed = await self.kind_of(request.code).redeem(request.user_id, request.code)
        return BaseUseCaseResponse(RedeemCodeResponse(redeemed=redeemed))
