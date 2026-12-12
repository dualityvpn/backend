"""What the customer bot tells a user outside a conversation, queued for the task worker."""
import logging
from datetime import datetime
from uuid import UUID

from adapters.notifications.telegram_messages import TelegramNotice, local_date, notice_language, notice_text
from model.account import UserAccount
from model.payments.telegram_stars import TelegramStarsPayment
from settings import Settings

logger = logging.getLogger(__name__)


def site_url(language_code: str | None) -> str:
    """The website in the user's language (English for any other)."""
    return f"{str(Settings.TELEGRAM_SITE_URL).rstrip('/')}/{notice_language(language_code)}"


# The policies on the website (/<language>/legal/<page>).
LEGAL_PAGES = ("tos", "privacy", "bandwidth")
# The policies the /start greeting links to, with their buttons' labels.
DOCUMENT_BUTTONS: tuple[tuple[str, TelegramNotice], ...] = (
    ("tos", TelegramNotice.BOT_TOS_BUTTON),
    ("privacy", TelegramNotice.BOT_PRIVACY_BUTTON),
)


def legal_url(page: str, language_code: str | None) -> str:
    """One of the ``LEGAL_PAGES`` on the website, in the user's language."""
    return f"{site_url(language_code)}/legal/{page}"


def chat_keyboard(language_code: str | None, website: bool, documents: bool = False) -> dict | None:
    """
    The buttons of a bot chat message: the Mini App first, then, with ``website``,
    a plain link to the website ("Our website"), then, with ``documents``, the
    Terms of Service and the Privacy Policy. The links are for chat messages
    only, never the Mini App. None when there is no button.
    """
    rows: list[list[dict]] = []
    if Settings.TELEGRAM_MINI_APP_URL:
        rows.append([{"text": notice_text(TelegramNotice.BOT_OPEN_BUTTON, language_code),
                      "web_app": {"url": str(Settings.TELEGRAM_MINI_APP_URL)}}])
    if website and Settings.TELEGRAM_SITE_URL:
        rows.append([{"text": notice_text(TelegramNotice.BOT_WEBSITE_BUTTON, language_code),
                      "url": site_url(language_code)}])
    if documents and Settings.TELEGRAM_SITE_URL:
        rows.extend([{"text": notice_text(label, language_code), "url": legal_url(page, language_code)}]
                    for page, label in DOCUMENT_BUTTONS)
    return {"inline_keyboard": rows} if rows else None


def payment_result(access_until: datetime | None, language_code: str | None) -> tuple[TelegramNotice, dict[str, str]]:
    """The notice for a charge registered in Adapty: with its expiry when Adapty reported one."""
    if access_until is None:
        return TelegramNotice.BOT_PAYMENT_REGISTERED, {}
    return TelegramNotice.BOT_PAYMENT_GRANTED, {"until": local_date(access_until, language_code)}


async def queue(account: UUID, chat_id: int | None, text: str, reply_markup: dict | None = None) -> bool:
    """Queue one message. Never raises; False when nothing was queued."""
    if not chat_id:
        return False
    try:
        from adapters.notifications.telegram_adapter import TelegramMessage
        from tasks.notifications.send_telegram import SendTelegramEvent
        return await SendTelegramEvent.raise_background(
            TelegramMessage(account=account, chat_id=chat_id, text=text, reply_markup=reply_markup)
        )
    except Exception as e:  # noqa
        logger.warning("telegram message not queued (%s): account=%s", type(e).__name__, account)
        return False


async def tell(user: UserAccount, notice: TelegramNotice, buttons: bool = False, **params: str) -> bool:
    """
    Queue ``notice`` for the account's Telegram identity, in its language; with
    ``buttons``, the Mini App button and the link to the website.
    Never raises.
    """
    return await queue(
        user.uuid, user.telegram_id, notice_text(notice, user.language_code, **params),
        chat_keyboard(user.language_code, website=True) if buttons else None,
    )


async def notify_payment_result(user: UserAccount | None, payment: TelegramStarsPayment) -> bool:
    """Tell the payer a registered charge's result: the webhook's reply text, with the Mini App button."""
    language_code = user.language_code if user else None
    notice, params = payment_result(payment.access_until if payment.access_confirmed else None, language_code)
    return await queue(
        payment.user_id, payment.telegram_id, notice_text(notice, language_code, **params),
        chat_keyboard(language_code, website=False),
    )


async def ask_email_change_approval(user: UserAccount, new_address: str, approval_link: str) -> bool:
    """Ask the account's Telegram identity to approve ``new_address`` as its email. Never raises."""
    text = notice_text(TelegramNotice.EMAIL_CHANGE_APPROVE, user.language_code, email=new_address)
    button = {"text": notice_text(TelegramNotice.EMAIL_CHANGE_BUTTON, user.language_code), "url": approval_link}
    return await queue(user.uuid, user.telegram_id, text, {"inline_keyboard": [[button]]})
