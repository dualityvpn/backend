"""Selling: the price list, the pre-checkout decision and the invoice link."""
from datetime import UTC, datetime, timedelta
from typing import Self, TypeVar

from adapters.notifications.telegram_messages import TelegramNotice, local_date, notice_text
from adapters.telegram.customer_bot import TelegramCustomerBotClient, TelegramDeliveryError
from model.account import UserAccount
from duality_config.catalog import CatalogEntry, InstalledConfig, discounted_stars
from model.payments.telegram_stars import STARS_CURRENCY
from sdk.datetimes import as_utc
from sdk.usecase import ApplicationError
from sdk.usecase.use_case import BaseUseCase, BaseUseCaseResponse
from settings import Settings
from usecases.api.auth.telegram_auth.base import BaseTelegramAuthUseCase
from usecases.api.partner.follower_discount import FollowerDiscountResponse, FollowerDiscountUseCase
from usecases.api.profile.base import BaseProfileUseCase

from . import payments
from .exceptions import REFUSAL_NOTICE, PurchaseRefusal
from .models import (
    CreateStarsInvoiceRequest,
    CreateStarsInvoiceResponse,
    ListStarsProductsRequest,
    ListStarsProductsResponse,
    PrecheckStarsPaymentRequest,
    PrecheckStarsPaymentResponse,
    StarsProduct,
    StarsPurchase,
)
from .payload import InvoicePayload

# Telegram Stars sells subscriptions of one period only (createInvoiceLink:
# subscription_period "must always be 2592000 (30 days)"), so only a monthly
# product is sold, as a subscription that renews every 30 days.
SUBSCRIPTION_PERIOD = timedelta(days=30)
PERIOD_DAYS: dict[int, int] = {1: SUBSCRIPTION_PERIOD.days}


def period_days(product: CatalogEntry) -> int | None:
    """Days one payment of the product gives; None for a product Telegram cannot sell as a subscription."""
    return PERIOD_DAYS.get(product.period_months)


# A cancelled Stars subscription may be bought again this close to its end (the
# new period overlaps the rest of the old one by at most this much).
RENEW_WINDOW = timedelta(days=3)

Refused = TypeVar("Refused", bound=PrecheckStarsPaymentResponse)


class BaseStarsUseCase(BaseUseCase):

    @classmethod
    def find_product(cls, product_id: str | None) -> CatalogEntry | None:
        """A product sold for Stars that has a period and a USD price (Adapty needs it); None otherwise."""
        product = InstalledConfig.catalog().get_telegram_stars_product(product_id)
        if not product or not period_days(product):
            return None
        if not product.price_usd:
            return None
        return product

    @classmethod
    def sold_product_id(cls, purchase: StarsPurchase) -> str | None:
        """The product a purchase is for, from its invoice payload; None for a payload that is not ours."""
        payload = InvoicePayload.parse(purchase.invoice_payload)
        return payload.product_id if payload else None

    @classmethod
    def offer_refusal(cls, purchase: StarsPurchase, user: UserAccount | None = None) -> PurchaseRefusal | None:
        """
        What is wrong with the offer itself: the payload, the currency, the
        product, the amount. With ``user``, also that the invoice was made for
        this account.
        """
        if purchase.currency != STARS_CURRENCY:
            return PurchaseRefusal.UNSUPPORTED_CURRENCY
        payload = InvoicePayload.parse(purchase.invoice_payload)
        if not payload:
            return PurchaseRefusal.INVALID_PAYLOAD
        if user is not None and payload.user_id != user.uuid:
            return PurchaseRefusal.PAYLOAD_MISMATCH
        product = cls.find_product(payload.product_id)
        if not product:
            return PurchaseRefusal.UNKNOWN_PRODUCT
        if purchase.total_amount != payload.price_stars(product.telegram_stars_price):
            return PurchaseRefusal.AMOUNT_MISMATCH
        return None

    @classmethod
    async def stars_discount_of(cls, user: UserAccount | None) -> int | None:
        """
        The percent of the partner follower's discount the account holds for Stars, None when it holds none: a
        first purchase at it is a one-off invoice of one period, not a subscription, so the discount never renews.
        """
        if user is None:
            return None
        discount: FollowerDiscountResponse = await FollowerDiscountUseCase.follower_discount_of(user.uuid,
                                                                                               datetime.now(UTC))
        return discount.percent if discount.active and discount.telegram_stars else None

    @classmethod
    async def discount_refusal(cls, purchase: StarsPurchase, user: UserAccount | None) -> PurchaseRefusal | None:
        """A discounted invoice is paid only while its account still holds the discount (before the charge)."""
        payload = InvoicePayload.parse(purchase.invoice_payload)
        if payload is None or payload.discount_percent is None:
            return None
        if await cls.stars_discount_of(user) is None:
            return PurchaseRefusal.OFFER_ENDED
        return None

    def refused(
            self, response_class: type[Refused], refusal: PurchaseRefusal, user: UserAccount | None,
            product_id: str | None,
    ) -> BaseUseCaseResponse[Refused]:
        """The refusal as the client gets it: ``ok`` false, the reason, a text in the user's language."""
        self.logger.info(
            "stars purchase refused: %s: product_id=%s", refusal.value, product_id,
            extra={"user_id": str(user.uuid) if user else None},
        )
        language_code: str | None = user.language_code if user else None
        until: str = ""
        if user and user.tier.active_until:
            until = local_date(user.tier.active_until, language_code)
        message: str = notice_text(REFUSAL_NOTICE.get(refusal, TelegramNotice.PURCHASE_UNAVAILABLE), language_code,
                                   days=str(RENEW_WINDOW.days), until=until)
        return BaseUseCaseResponse(response_class(ok=False, reason=refusal.value, message=message))

    @classmethod
    async def buyer_refusal(cls, user: UserAccount | None) -> PurchaseRefusal | None:
        if not user:
            return PurchaseRefusal.NO_ACCOUNT
        if user.is_suspended:
            return PurchaseRefusal.ACCOUNT_SUSPENDED
        if not user.legal_info.all_accepted:
            return PurchaseRefusal.POLICIES_NOT_ACCEPTED
        if user.tier.is_life_time:
            return PurchaseRefusal.LIFETIME
        refusal: PurchaseRefusal | None = await cls.subscription_refusal(user)
        if refusal:
            return refusal
        if await cls.has_open_stars_subscription(user):
            return PurchaseRefusal.STARS_SUBSCRIPTION_OPEN
        return None

    @classmethod
    async def subscription_refusal(cls, user: UserAccount) -> PurchaseRefusal | None:
        """From the account's tier: a subscription that runs."""
        # A new subscription while one runs would pay twice for the same days.
        # Renewals of a Stars subscription never come through here: Telegram
        # charges them itself, without a pre-checkout query.
        if not user.tier.has_active_subscription:
            return None
        stars = await payments.stars_subscription_of(user)
        if stars is None:
            return PurchaseRefusal.ALREADY_SUBSCRIBED
        if stars.renews:
            return PurchaseRefusal.STARS_SUBSCRIBED
        # Cancelled in Telegram: it ends at the end of its period.
        if as_utc(user.tier.active_until) - datetime.now(UTC) <= RENEW_WINDOW:
            return None
        return PurchaseRefusal.STARS_CANCELLED

    @classmethod
    async def has_open_stars_subscription(cls, user: UserAccount) -> bool:
        """A recorded Stars subscription payment of the user or the account that has not run out and still renews."""
        now: datetime = datetime.now(UTC)
        for charge in await payments.recurring_charges_of(user.telegram_id, user.uuid):
            if charge.renews is False:
                # Cancelled in Telegram: the tier rules decide (it may be bought again near its end).
                continue
            ends: datetime | None = as_utc(charge.subscription_expires_at or charge.access_until)
            if ends is not None and ends > now:
                return True
        return False


class ListStarsProductsUseCase(BaseStarsUseCase):
    """The Telegram Stars price list, from duality-config."""

    async def __execute__(
        self: Self,
        request: ListStarsProductsRequest,
    ) -> BaseUseCaseResponse[ListStarsProductsResponse]:
        percent: int | None = None
        if request.user_id is not None:
            percent = await self.stars_discount_of(await BaseProfileUseCase.find_user(request.user_id))
        products = [
            StarsProduct(
                product_id=product.config_product_id,
                access_level=product.access_level,
                period_days=period_days(product),
                price_stars=product.telegram_stars_price,
                offer_price_stars=(None if percent is None else
                                   discounted_stars(product.telegram_stars_price, percent)),
            )
            for product in InstalledConfig.catalog().get_telegram_stars_products()
            if period_days(product)
        ]
        return BaseUseCaseResponse(ListStarsProductsResponse(products))


class PrecheckStarsPaymentUseCase(BaseStarsUseCase):
    """
    The answer to Telegram's pre-checkout query: may this user buy this now?

    Asked before anything is charged. Refuses what the grant could not turn into
    access: a wrong offer, and an account already entitled by a store or for life.
    """

    async def __execute__(
        self: Self,
        request: PrecheckStarsPaymentRequest,
    ) -> BaseUseCaseResponse[PrecheckStarsPaymentResponse]:
        user: UserAccount | None = await BaseTelegramAuthUseCase.find_user_by_telegram_id(request.telegram_id)
        refusal: PurchaseRefusal | None = (self.offer_refusal(request, user) or await self.invoice_paid(request)
                                           or await self.buyer_refusal(user)
                                           or await self.discount_refusal(request, user))
        if refusal:
            return self.refused(PrecheckStarsPaymentResponse, refusal, user, self.sold_product_id(request))
        return BaseUseCaseResponse(PrecheckStarsPaymentResponse(ok=True))

    @staticmethod
    async def invoice_paid(request: PrecheckStarsPaymentRequest) -> PurchaseRefusal | None:
        """Every invoice link is for one payment: one with a recorded charge is not paid again."""
        if await payments.charges_of_invoice(request.invoice_payload):
            return PurchaseRefusal.INVOICE_ALREADY_PAID
        return None

class CreateStarsInvoiceUseCase(BaseStarsUseCase):
    """
    The invoice link the Mini App pays with (``Telegram.WebApp.openInvoice``),
    created with the customer bot's token. Refused for the same reasons as a
    pre-checkout query. The invoice carries the payload (payload.py) that
    precheck and grant validate: this account and this product.
    """

    # Telegram's limits for createInvoiceLink.
    MAX_TITLE = 32
    MAX_DESCRIPTION = 255

    async def __execute__(
        self: Self,
        request: CreateStarsInvoiceRequest,
    ) -> BaseUseCaseResponse[CreateStarsInvoiceResponse]:
        user: UserAccount | None = await BaseProfileUseCase.find_user(request.token.user_id)
        product: CatalogEntry | None = self.find_product(request.product_id)
        refusal: PurchaseRefusal | None = await self.invoice_refusal(user, product)
        if refusal:
            return self.refused(CreateStarsInvoiceResponse, refusal, user, request.product_id)
        if not Settings.TELEGRAM_CUSTOMER_BOT_TOKEN:
            raise ApplicationError(status=503, message="Telegram payments are not configured")

        payload, subscription_period = self.invoice_terms(product, user, await self.stars_discount_of(user))
        title, description = self.invoice_texts(product, user.language_code, payload.discount_percent)
        client = TelegramCustomerBotClient(bot_token=Settings.TELEGRAM_CUSTOMER_BOT_TOKEN)
        try:
            link: str = await client.create_invoice_link(
                title=title,
                description=description,
                payload=str(payload),
                price_stars=payload.price_stars(product.telegram_stars_price),
                price_label=title,
                subscription_period=subscription_period,
            )
        except TelegramDeliveryError as error:
            # The error names only the kind of failure; nothing of the request is passed on.
            self.logger.warning("stars invoice: Telegram failed (%s): user_id=%s", error, user.uuid)
            raise ApplicationError(status=502, message="Telegram is unavailable, try again")
        finally:
            await client.close()
        return BaseUseCaseResponse(CreateStarsInvoiceResponse(ok=True, invoice_link=link))

    @classmethod
    def invoice_terms(cls, product: CatalogEntry, user: UserAccount,
                      discount_percent: int | None) -> tuple[InvoicePayload, int | None]:
        """
        The payload and the subscription period of the invoice: a subscription renewing every 30 days at the
        product's price, or, for an account holding a follower's discount, one period paid once at the discount.
        """
        if discount_percent is None:
            return (InvoicePayload.new(product.config_product_id, user.uuid),
                    int(SUBSCRIPTION_PERIOD.total_seconds()))
        return InvoicePayload.discounted(product.config_product_id, user.uuid, discount_percent), None

    @classmethod
    async def invoice_refusal(cls, user: UserAccount | None, product: CatalogEntry | None) -> PurchaseRefusal | None:
        # Stars are paid by a Telegram user: an account without a Telegram identity has nobody to pay.
        if not user or not user.telegram_id:
            return PurchaseRefusal.NO_ACCOUNT
        if not product:
            return PurchaseRefusal.UNKNOWN_PRODUCT
        return await cls.buyer_refusal(user)

    @classmethod
    def invoice_texts(cls, product: CatalogEntry, language_code: str | None,
                      discount_percent: int | None = None) -> tuple[str, str]:
        """
        Title and description of the invoice, in the user's language, within Telegram's limits; with
        ``discount_percent``, of the one-off invoice at a follower's discount.
        """
        params = dict(plan=product.access_level.capitalize(), days=str(period_days(product)),
                      percent=str(discount_percent))
        description = (TelegramNotice.INVOICE_DESCRIPTION if discount_percent is None
                       else TelegramNotice.INVOICE_DESCRIPTION_DISCOUNTED)
        return (
            notice_text(TelegramNotice.INVOICE_TITLE, language_code, **params)[:cls.MAX_TITLE],
            notice_text(description, language_code, **params)[:cls.MAX_DESCRIPTION],
        )
