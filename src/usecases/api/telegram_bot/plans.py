"""
/plans of the customer bot: the plans sold with the payment methods of the catalogue outside Telegram Stars, their
prices per method, and the payment link of a method a provider takes. A method without one is shown, and its button
says that it is temporarily unavailable, with the way to support.
"""
from uuid import UUID

from adapters.notifications.telegram_messages import TelegramNotice, notice_text, price_text
from usecases.api.subscription.payment_methods.methods import ListPaymentMethodsUseCase, StartExternalPaymentUseCase
from usecases.api.subscription.payment_methods.models import (ListPaymentMethodsRequest, PaymentMethodOffer,
                                                              PaymentMethodPrice, StartExternalPaymentRequest)

from .models import UpdateUser
from .partner import ChatReply

PLANS_COMMAND = "/plans"
# The callback data of the /plans buttons: the list, a product ("plans:<product>"), a method of it
# ("plans:<product>:<method>"), and the way to support.
PLANS_CALLBACK = "plans"
SUPPORT = "support"
# The periods a plan is named by; a product of another period is not listed.
PERIODS: dict[int, TelegramNotice] = {1: TelegramNotice.PLANS_MONTH, 12: TelegramNotice.PLANS_YEAR}


def plans_button_of(callback_data: str | None) -> list[str] | None:
    """
    What a /plans button names after its prefix: [] the list, [product], [product, method], ["support"]; None for
    the data of another button.
    """
    if callback_data == PLANS_CALLBACK:
        return []
    if not callback_data or not callback_data.startswith(f"{PLANS_CALLBACK}:"):
        return None
    return callback_data.split(":")[1:]


class PlansChat:
    """What the customer bot answers /plans and its buttons for ``sender``."""

    def __init__(self, sender: UpdateUser):
        self.sender = sender
        self.language_code = sender.language_code

    def text(self, notice: TelegramNotice, **params: str) -> str:
        return notice_text(notice, self.language_code, **params)

    def callback_button(self, notice: TelegramNotice, data: str, **params: str) -> list[dict]:
        """A row of one button that sends ``data`` back."""
        return [{"text": self.text(notice, **params), "callback_data": data}]

    async def priced(self) -> list[tuple[PaymentMethodOffer, PaymentMethodPrice]]:
        """Each method with each product it sells, of a period PERIODS names, in catalogue order."""
        response = await ListPaymentMethodsUseCase().execute(ListPaymentMethodsRequest(
            language_code=self.language_code))
        offers: list[PaymentMethodOffer] = response.value.root if bool(response) else []
        return [(offer, price) for offer in offers for price in offer.prices if price.period_months in PERIODS]

    def name(self, price: PaymentMethodPrice) -> dict[str, str]:
        """The plan and period of a product, as the texts name them."""
        return {"plan": price.access_level.capitalize(), "period": self.text(PERIODS[price.period_months])}

    async def plans(self) -> ChatReply:
        """``/plans`` and Back from a product: a button per product, in catalogue order."""
        products: dict[str, PaymentMethodPrice] = {}
        for _, price in await self.priced():
            products.setdefault(price.product_id, price)
        if not products:
            return ChatReply(self.text(TelegramNotice.PLANS_EMPTY))
        rows = [[{"text": "{plan} · {period}".format(**self.name(price)),
                  "callback_data": f"{PLANS_CALLBACK}:{product_id}"}] for product_id, price in products.items()]
        return ChatReply(self.text(TelegramNotice.PLANS_CHOOSE), {"inline_keyboard": rows})

    async def product(self, product_id: str) -> ChatReply:
        """A product: its price with each method that sells it, a button per method, and Back."""
        priced = [(offer, price) for offer, price in await self.priced() if price.product_id == product_id]
        if not priced:
            return await self.plans()
        rows = [self.callback_button(TelegramNotice.PLANS_PAY_BUTTON,
                                     f"{PLANS_CALLBACK}:{product_id}:{offer.method_id}",
                                     price=price_text(price.price, price.currency), method=offer.label)
                for offer, price in priced]
        rows.append(self.callback_button(TelegramNotice.PLANS_BACK_BUTTON, PLANS_CALLBACK))
        return ChatReply(self.text(TelegramNotice.PLANS_PRODUCT, **self.name(priced[0][1])), {"inline_keyboard": rows})

    async def pay(self, product_id: str, method_id: str, user_id: UUID | None) -> ChatReply:
        """
        The payment link of a method a provider takes, for the sender's account. A method without a provider, or one
        whose link could not be made, is temporarily unavailable: support and Back.
        """
        found = next(((offer, price) for offer, price in await self.priced()
                      if offer.method_id == method_id and price.product_id == product_id), None)
        if found is None:
            return await self.plans()
        offer, price = found
        back = self.callback_button(TelegramNotice.PLANS_BACK_BUTTON, f"{PLANS_CALLBACK}:{product_id}")
        if offer.available and user_id:
            response = await StartExternalPaymentUseCase().execute(StartExternalPaymentRequest(
                user_id=user_id, method_id=method_id, product_id=product_id))
            if bool(response):
                amount = price_text(price.price, price.currency)
                link = [{"text": self.text(TelegramNotice.PLANS_PAY_BUTTON, price=amount, method=offer.label),
                         "url": response.value.payment_url}]
                return ChatReply(self.text(TelegramNotice.PLANS_PAY_LINK, price=amount, method=offer.label,
                                           **self.name(price)),
                                 {"inline_keyboard": [link, back]})
        support = self.callback_button(TelegramNotice.COMMAND_SUPPORT, f"{PLANS_CALLBACK}:{SUPPORT}")
        return ChatReply(self.text(TelegramNotice.PLANS_METHOD_UNAVAILABLE, method=offer.label),
                         {"inline_keyboard": [support, back]})
