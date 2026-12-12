"""The customer bot's updates (docs/TELEGRAM.md, "Delivered once", says which are delivered again)."""
import asyncio
from typing import Self
from uuid import UUID

from pydantic import ValidationError

from adapters.notifications.telegram_messages import TelegramNotice, notice_text
from adapters.telegram.alert import alert
from adapters.telegram.customer_bot import TelegramCustomerBotClient, TelegramDeliveryError
from model.partner import INVITE_START_PREFIX, SIGNUP_START, is_linked_code
from sdk.usecase.use_case import BaseUseCase, BaseUseCaseResponse
from settings import Settings
from usecases.api.auth.telegram_auth.request import EnsureTelegramAccountRequest
from usecases.api.auth.telegram_auth.usecase import EnsureTelegramAccountUseCase
from usecases.api.code.models import RedeemCodeRequest
from usecases.api.code.redeem import RedeemCodeUseCase
from usecases.api.partner.links import PartnerLinkOfStartUseCase, RecordPartnerLinkEntryUseCase
from usecases.api.partner.models import (PartnerLinkStartRequest, PartnerLinkStartResponse,
                                         RecordPartnerLinkEntryRequest)
from usecases.api.subscription.telegram_stars.models import (
    GrantStarsPaymentRequest,
    GrantStarsPaymentResponse,
    PrecheckStarsPaymentRequest,
)
from usecases.api.subscription.telegram_stars.grant import GrantStarsPaymentUseCase
from usecases.api.subscription.telegram_stars.purchase import PrecheckStarsPaymentUseCase
from usecases.api.subscription.telegram_stars.renewal import (
    RenewalState,
    UpdateStarsRenewalRequest,
    UpdateStarsRenewalUseCase,
)
from usecases.api.subscription.telegram_stars.void import VoidStarsPaymentRequest, VoidStarsPaymentUseCase
from usecases.storage.shortcuts import cache_storage

from .exceptions import RedeliverUpdate, UpdateInProgress
from .notices import LEGAL_PAGES, chat_keyboard, legal_url, payment_result
from .partner import PARTNER_COMMAND, PAYOUT_COMMAND, WALLET_COMMAND, ChatReply, PartnerChat, terms_version_of
from .plans import PLANS_COMMAND, SUPPORT, PlansChat, plans_button_of
from .models import (
    BotSubscriptionUpdated,
    CallbackQuery,
    Handled,
    HandleTelegramUpdateRequest,
    HandleTelegramUpdateResponse,
    PreCheckoutQuery,
    RefundedPayment,
    SuccessfulPayment,
    TelegramUpdate,
    UpdateMessage,
    UpdateUser,
)

START_COMMAND = "/start"
# Commands Telegram's Stars payment rules ask for, with their reply.
REPLY_COMMANDS: dict[str, TelegramNotice] = {
    "/terms": TelegramNotice.BOT_TERMS,
    "/support": TelegramNotice.BOT_SUPPORT,
    "/paysupport": TelegramNotice.BOT_PAYSUPPORT,
}
# The partner commands (usecases/api/telegram_bot/partner.py), with what each is taken for.
PARTNER_COMMANDS: dict[str, Handled] = {
    PARTNER_COMMAND: Handled.PARTNER,
    WALLET_COMMAND: Handled.PARTNER_WALLET,
    PAYOUT_COMMAND: Handled.PARTNER_PAYOUT,
}
# Chat replies that also link the website.
WEBSITE_BUTTON_REPLIES = {TelegramNotice.BOT_PAYSUPPORT}
PRIVATE_CHAT = "private"
SUBSCRIPTION_STATES: dict[RenewalState, Handled] = {
    RenewalState.CANCELED: Handled.SUBSCRIPTION_CANCELED,
    RenewalState.ACTIVE: Handled.SUBSCRIPTION_ACTIVE,
    RenewalState.FAILED: Handled.SUBSCRIPTION_FAILED,
}

# Telegram waits 10 seconds for the answer to a pre-checkout query.
PRECHECK_DECISION_TIMEOUT = 5.0
PRECHECK_ANSWER_TIMEOUT = 4.0
MESSAGE_TIMEOUT = 5.0

UPDATE_DONE_TTL = 7 * 24 * 3600
UPDATE_IN_PROGRESS_TTL = 120
DONE = b"done"
IN_PROGRESS = b"processing"


def command_of(text: str | None) -> str:
    """The command a message starts with, without the bot's @name: "/start@ExampleVpnBot x" -> "/start"."""
    first_word: str = (text or "").split(" ")[0]
    return first_word.split("@")[0].lower()


def is_private_user_message(message: UpdateMessage | None) -> bool:
    """A message a person wrote to the bot in a private chat."""
    if not message or not message.sender:
        return False
    if message.sender.is_bot:
        return False
    return message.chat.type == PRIVATE_CHAT


def was_refunded(response: BaseUseCaseResponse) -> bool:
    """A refused charge the grant returned to the payer (who is told so by the grant)."""
    data = response.get_error().data
    return isinstance(data, dict) and bool(data.get("refunded"))


def is_transient(response: BaseUseCaseResponse) -> bool:
    """A failure that may pass when tried again (5xx)."""
    return (response.get_error().status or 500) >= 500


class HandleTelegramUpdateUseCase(BaseUseCase):

    async def __execute__(
        self: Self,
        request: HandleTelegramUpdateRequest,
    ) -> BaseUseCaseResponse[HandleTelegramUpdateResponse]:
        try:
            update = TelegramUpdate.model_validate(request.update)
        except ValidationError:
            # Not something this bot reads: accepted, so Telegram does not send it again.
            return self.result(Handled.IGNORED)

        if not await self.claim(update.update_id):
            return self.result(Handled.DUPLICATE)
        self.bot = TelegramCustomerBotClient(bot_token=Settings.TELEGRAM_CUSTOMER_BOT_TOKEN)
        try:
            handled: Handled = await self.dispatch(update)
        except RedeliverUpdate:
            await self.release(update.update_id)
            raise
        except Exception as e:  # noqa
            # Repeating the update would repeat the failure: accepted, and visible in the log.
            self.logger.exception("telegram update failed (%s): update_id=%s", type(e).__name__, update.update_id)
            handled = Handled.FAILED
        finally:
            await self.bot.close()
        await self.done(update.update_id)
        return self.result(handled)

    async def dispatch(self, update: TelegramUpdate) -> Handled:
        if update.pre_checkout_query:
            return await self.pre_checkout(update.pre_checkout_query)
        if update.subscription:
            return await self.subscription_changed(update.subscription)
        if update.callback_query:
            return await self.button_pressed(update.callback_query)
        message: UpdateMessage | None = update.message
        if message and message.refunded_payment:
            # Before the sender check: the Bot API does not document the sender of this service message.
            return await self.refunded_payment(message.refunded_payment)
        if not is_private_user_message(message):
            return Handled.IGNORED
        if message.successful_payment:
            return await self.successful_payment(message.sender, message.successful_payment)
        command: str = command_of(message.text)
        if command == START_COMMAND:
            return await self.start(message.sender, message.text)
        if command in REPLY_COMMANDS:
            return await self.reply_command(message.sender, command)
        if command in PARTNER_COMMANDS:
            return await self.partner_command(message.sender, command, message.text)
        if command == PLANS_COMMAND:
            await self.reply(message.sender, await PlansChat(message.sender).plans())
            return Handled.PLANS
        await self.say(message.sender, TelegramNotice.BOT_OPEN_APP)
        return Handled.MESSAGE

    async def start(self, sender: UpdateUser, text: str) -> Handled:
        """
        Make sure the sender has an account, remember where they came from, greet with the Mini App button. A start
        parameter of the form of a code (a partner's share link, t.me/<bot>?start=<code>) is also entered for the
        account, as the "Enter a code" field enters it. A partner link's parameter (``<CODE>-<slug>``, the Telegram
        button of /r/<CODE>/<slug>) enters the code and, when it is applied, records that the account came through
        the link; the whole parameter stays the signup source.
        """
        parts: list[str] = text.split(maxsplit=1)
        signup_source: str | None = parts[1].strip() if len(parts) > 1 else None
        if signup_source == SIGNUP_START:
            return await self.partner_signup(sender)
        if signup_source and signup_source.startswith(INVITE_START_PREFIX):
            return await self.partner_invite(sender, signup_source.removeprefix(INVITE_START_PREFIX))
        user_id: UUID | None = await self.ensure_account(sender, signup_source=signup_source)
        link: PartnerLinkStartResponse | None = await self.partner_link_of(signup_source) if user_id else None
        code: str | None = link.code if link else signup_source
        applied: bool = bool(user_id and code and is_linked_code(code) and await self.enter_code(sender, user_id, code))
        if applied and link:
            await RecordPartnerLinkEntryUseCase().execute(RecordPartnerLinkEntryRequest(
                link_id=link.link_id, campaign_id=link.campaign_id, user_id=user_id))
        await self.say(sender, TelegramNotice.BOT_WELCOME, website=True, documents=True)
        return Handled.START_CODE_APPLIED if applied else Handled.START

    @staticmethod
    async def partner_link_of(start_param: str | None) -> PartnerLinkStartResponse | None:
        """The partner link a start parameter ``<CODE>-<slug>`` names (its page's Telegram button); None otherwise."""
        if not start_param:
            return None
        response = await PartnerLinkOfStartUseCase().execute(PartnerLinkStartRequest(start_param=start_param))
        return response.value if bool(response) else None

    async def enter_code(self, sender: UpdateUser, user_id: UUID, code: str) -> bool:
        """
        Enter ``code`` for the account and tell the sender when it was applied. A start parameter that is no code,
        or a code the account cannot take (its own, used already, unknown), is only logged: the greeting follows.
        """
        response = await RedeemCodeUseCase().execute(RedeemCodeRequest(user_id=user_id, code=code))
        if response.has_errors():
            self.logger.info("telegram bot: start code not applied (%s)", type(response.get_error()).__name__)
            return False
        await self.say(sender, TelegramNotice.BOT_CODE_APPLIED, code=code.upper())
        return True

    async def partner_signup(self, sender: UpdateUser) -> Handled:
        """``/start partner``: the sender's account (no signup source), then the account becomes a partner."""
        chat = await self.partner_chat(sender)
        await self.reply(sender, await chat.sign_up() if chat else self.partner_unavailable(sender))
        return Handled.PARTNER_SIGNUP

    async def button_pressed(self, query: CallbackQuery) -> Handled:
        """
        A button of a bot message. "I accept the Partner Terms": the sender's account accepts them and becomes a
        partner (or, a partner already, has the acceptance recorded). A button of /plans: its next step. Any other
        button is only answered.
        """
        try:
            await self.bot.answer_callback_query(query.id, timeout=MESSAGE_TIMEOUT)
        except TelegramDeliveryError as error:
            self.logger.info("telegram bot: button press not answered (%s)", error)
        if query.sender.is_bot:
            return Handled.IGNORED
        plans_button: list[str] | None = plans_button_of(query.data)
        if plans_button is not None:
            return await self.plans_button(query.sender, plans_button)
        version: str | None = terms_version_of(query.data)
        if version is None:
            return Handled.IGNORED
        chat = await self.partner_chat(query.sender)
        reply = await chat.sign_up(accepted_version=version) if chat else self.partner_unavailable(query.sender)
        await self.reply(query.sender, reply)
        return Handled.PARTNER_TERMS

    async def plans_button(self, sender: UpdateUser, names: list[str]) -> Handled:
        """A /plans button: the list, a product, a method of a product (for the sender's account), or support."""
        chat = PlansChat(sender)
        if names == [SUPPORT]:
            return await self.reply_command(sender, "/support")
        if len(names) == 1:
            await self.reply(sender, await chat.product(names[0]))
            return Handled.PLANS_PRODUCT
        if len(names) == 2:
            product_id, method_id = names
            await self.reply(sender, await chat.pay(product_id, method_id, await self.ensure_account(sender)))
            return Handled.PLANS_PAY
        await self.reply(sender, await chat.plans())
        return Handled.PLANS

    async def partner_invite(self, sender: UpdateUser, token: str) -> Handled:
        """``/start partner_<token>``: the sender's account, then the invite (the token is no signup source)."""
        chat = await self.partner_chat(sender)
        await self.reply(sender, await chat.accept_invite(token) if chat else self.partner_unavailable(sender))
        return Handled.PARTNER_INVITE

    async def partner_command(self, sender: UpdateUser, command: str, text: str) -> Handled:
        """/partner, /partner_wallet <address>, /partner_payout, for the sender's account."""
        chat = await self.partner_chat(sender)
        if chat is None:
            reply = self.partner_unavailable(sender)
        elif command == WALLET_COMMAND:
            parts: list[str] = text.split(maxsplit=1)
            reply = await chat.set_wallet(parts[1].strip() if len(parts) > 1 else "")
        elif command == PAYOUT_COMMAND:
            reply = await chat.request_payout()
        else:
            reply = await chat.overview()
        await self.reply(sender, reply)
        return PARTNER_COMMANDS[command]

    async def partner_chat(self, sender: UpdateUser) -> PartnerChat | None:
        """The partner commands of the sender's account, made when there is none; None when it could not be."""
        user_id: UUID | None = await self.ensure_account(sender)
        return PartnerChat(sender, user_id) if user_id else None

    @staticmethod
    def partner_unavailable(sender: UpdateUser) -> ChatReply:
        return ChatReply(notice_text(TelegramNotice.PARTNER_UNAVAILABLE, sender.language_code))

    async def reply_command(self, sender: UpdateUser, command: str) -> Handled:
        notice: TelegramNotice = REPLY_COMMANDS[command]
        await self.say(sender, notice, website=notice in WEBSITE_BUTTON_REPLIES,
                       **command_params(notice, sender.language_code))
        return Handled(command.lstrip("/"))

    async def ensure_account(self, sender: UpdateUser, signup_source: str | None = None) -> UUID | None:
        """The sender's account, made when there is none; None when it could not be."""
        response = await EnsureTelegramAccountUseCase().execute(EnsureTelegramAccountRequest(
            telegram_id=sender.id,
            language_code=sender.language_code,
            signup_source=signup_source,
        ))
        # Without an account the user can still open the Mini App, whose login creates it.
        if not bool(response):
            self.logger.warning("telegram bot: account not ensured: %s", response.get_error())
            return None
        return response.value.user_id

    async def pre_checkout(self, query: PreCheckoutQuery) -> Handled:
        """Answer "may this be paid?" from the precheck; slow or failed is a refusal (nothing is charged yet)."""
        ok: bool = False
        error_message: str = notice_text(TelegramNotice.PURCHASE_UNAVAILABLE, query.sender.language_code)
        try:
            response = await asyncio.wait_for(
                PrecheckStarsPaymentUseCase().execute(PrecheckStarsPaymentRequest(
                    telegram_id=query.sender.id,
                    invoice_payload=query.invoice_payload,
                    total_amount=query.total_amount,
                    currency=query.currency,
                )),
                timeout=PRECHECK_DECISION_TIMEOUT,
            )
            if bool(response):
                ok = response.value.ok
                error_message = response.value.message or error_message
        except asyncio.TimeoutError:
            self.logger.warning("telegram bot: precheck timed out: query_id=%s", query.id)
        try:
            await self.bot.answer_pre_checkout_query(
                query.id, ok=ok, error_message=None if ok else error_message, timeout=PRECHECK_ANSWER_TIMEOUT
            )
        except TelegramDeliveryError as error:
            # Unanswered, Telegram cancels the payment itself after 10 seconds.
            self.logger.warning("telegram bot: pre-checkout answer not delivered (%s)", error)
        return Handled.PRE_CHECKOUT_OK if ok else Handled.PRE_CHECKOUT_REFUSED

    async def successful_payment(self, sender: UpdateUser, payment: SuccessfulPayment) -> Handled:
        """Record and grant a paid charge, and tell the user."""
        await self.ensure_account(sender)
        response = await GrantStarsPaymentUseCase().execute(GrantStarsPaymentRequest(
            telegram_id=sender.id,
            invoice_payload=payment.invoice_payload,
            telegram_payment_charge_id=payment.telegram_payment_charge_id,
            total_amount=payment.total_amount,
            currency=payment.currency,
            is_recurring=payment.is_recurring,
            is_first_recurring=payment.is_first_recurring,
            subscription_expiration_date=payment.subscription_expiration_date,
        ))
        if bool(response):
            return await self.tell_payment_result(sender, response.value)
        if is_transient(response):
            # Not recorded (the grant answers 200 for anything it recorded): Telegram must deliver it again.
            await alert(self.logger, "STARS_CHARGE_NOT_RECORDED", "asking Telegram to deliver again",
                        charge=payment.telegram_payment_charge_id)
            raise RedeliverUpdate(message="Charge not recorded, deliver again")
        # A refusal: recorded REJECTED, logged and reported by the grant (and returned when it is final).
        if was_refunded(response):
            return Handled.PAYMENT_REFUNDED
        await self.say(sender, TelegramNotice.BOT_PAYMENT_NOT_APPLIED)
        return Handled.PAYMENT_NOT_GRANTED

    async def tell_payment_result(self, sender: UpdateUser, granted: GrantStarsPaymentResponse) -> Handled:
        if granted.needs_review:
            await self.say(sender, TelegramNotice.BOT_PAYMENT_CHECKING)
            return Handled.PAYMENT_CHECKING
        if granted.pending:
            await self.say(sender, TelegramNotice.BOT_PAYMENT_PENDING)
            return Handled.PAYMENT_PENDING
        notice, params = payment_result(granted.access_until, sender.language_code)
        await self.say(sender, notice, **params)
        return Handled.PAYMENT_GRANTED

    async def subscription_changed(self, change: BotSubscriptionUpdated) -> Handled:
        """The user cancelled or re-enabled the renewal, or a renewal payment failed: Adapty is told."""
        if change.state not in SUBSCRIPTION_STATES:
            return Handled.SUBSCRIPTION_UNKNOWN
        response = await UpdateStarsRenewalUseCase().execute(UpdateStarsRenewalRequest(
            telegram_id=change.user.id, invoice_payload=change.invoice_payload, state=change.state,
        ))
        if bool(response):
            if not response.value.found:
                return Handled.SUBSCRIPTION_UNKNOWN
            return SUBSCRIPTION_STATES[change.state]
        if is_transient(response):
            self.logger.warning("telegram bot: renewal change not registered yet, asking for redelivery")
            raise RedeliverUpdate(message="Renewal change not registered, deliver again")
        self.logger.error("telegram bot: renewal change not registered (%s)", response.get_error())
        return Handled.SUBSCRIPTION_NOT_APPLIED

    async def refunded_payment(self, payment: RefundedPayment) -> Handled:
        """Telegram refunded a Stars payment: the refund is registered in Adapty."""
        response = await VoidStarsPaymentUseCase().execute(VoidStarsPaymentRequest(
            telegram_payment_charge_id=payment.telegram_payment_charge_id, refunded=True,
        ))
        if bool(response):
            return Handled.REFUND_RECORDED
        if is_transient(response):
            self.logger.warning("telegram bot: refund not applied yet, asking for redelivery: charge=%s",
                                payment.telegram_payment_charge_id)
            raise RedeliverUpdate(message="Refund not applied, deliver again")
        await alert(
            self.logger, "STARS_REFUND_NOT_APPLIED", f"telegram stars: REFUND of an unknown or unprocessable charge "
            f"({response.get_error()})", charge=payment.telegram_payment_charge_id,
        )
        return Handled.REFUND_NOT_APPLIED

    async def say(self, user: UpdateUser, notice: TelegramNotice, website: bool = False, documents: bool = False,
                  **params: str) -> bool:
        """
        Send a text with the Mini App button (the website link with ``website``, the policies with ``documents``);
        a failure is only logged.
        """
        try:
            await self.bot.send_message(
                chat_id=user.id,
                text=notice_text(notice, user.language_code, **params),
                reply_markup=chat_keyboard(user.language_code, website=website, documents=documents),
                timeout=MESSAGE_TIMEOUT,
            )
            return True
        except TelegramDeliveryError as error:
            self.logger.info("telegram bot: message not delivered (%s)", error)
            return False

    async def reply(self, user: UpdateUser, reply: ChatReply) -> bool:
        """Send a partner reply, with its buttons when it has any; a failure is only logged."""
        try:
            await self.bot.send_message(chat_id=user.id, text=reply.text, reply_markup=reply.reply_markup,
                                        timeout=MESSAGE_TIMEOUT)
            return True
        except TelegramDeliveryError as error:
            self.logger.info("telegram bot: message not delivered (%s)", error)
            return False

    @staticmethod
    def key(update_id: int) -> str:
        return f"telegram:update:{update_id}"

    async def claim(self, update_id: int) -> bool:
        """
        Take the update for this request.

        Returns:
            True to handle it; False when it was already handled

        Raises:
            UpdateInProgress: If another request is handling it now
        """
        try:
            cache = cache_storage()
            if await cache.set(self.key(update_id), IN_PROGRESS, nx=True, ex=UPDATE_IN_PROGRESS_TTL):
                return True
            state = await cache.get(self.key(update_id))
        except Exception as e:  # noqa
            # No bookkeeping: handle it anyway. The grant is idempotent by itself; a greeting may repeat.
            self.logger.warning("telegram bot: update bookkeeping unavailable (%s)", type(e).__name__)
            return True
        if state == DONE:
            return False
        raise UpdateInProgress()

    async def done(self, update_id: int) -> None:
        try:
            await cache_storage().set(self.key(update_id), DONE, ex=UPDATE_DONE_TTL)
        except Exception as e:  # noqa
            self.logger.warning("telegram bot: update %s not marked done (%s)", update_id, type(e).__name__)

    async def release(self, update_id: int) -> None:
        try:
            await cache_storage().delete(self.key(update_id))
        except Exception as e:  # noqa
            self.logger.warning("telegram bot: update %s not released (%s)", update_id, type(e).__name__)

    @staticmethod
    def result(handled: Handled) -> BaseUseCaseResponse[HandleTelegramUpdateResponse]:
        return BaseUseCaseResponse(HandleTelegramUpdateResponse(handled=handled))


def command_params(notice: TelegramNotice, language_code: str | None) -> dict[str, str]:
    """The links and the address the replies to /terms, /support and /paysupport show."""
    params: dict[str, str] = {"email": str(Settings.TELEGRAM_SUPPORT_EMAIL)}
    if notice == TelegramNotice.BOT_TERMS:
        for page in LEGAL_PAGES:
            params[page] = legal_url(page, language_code)
    return params
