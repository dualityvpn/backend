"""The address e-mails are sent from is the EMAIL_SENDER setting, carried by the message."""

from unittest.mock import patch

import pytest

from adapters.notifications.email_adapter import EmailMessage, EmailRecipient, HTMLContent, MailAdapter
from adapters.notifications.message_factory import MessageFactory
from settings import Settings


@pytest.mark.asyncio
async def test_the_adapter_sends_from_the_messages_sender():
    message = EmailMessage(
        subject="s",
        sender=EmailRecipient(email="noreply@example.org"),
        recipients=[EmailRecipient(email="user@example.com")],
        html=HTMLContent(raw="<b>x</b>"),
    )
    with patch("adapters.notifications.email_adapter.send") as send:
        await MailAdapter("key").send(message)
    sent, api_key = send.call_args.args
    assert sent.sender == "noreply@example.org"
    assert api_key == "key"


@pytest.mark.asyncio
async def test_the_factory_uses_the_email_sender_setting():
    message = await MessageFactory().welcome("user@example.com", "https://example.com/challenge/x")
    assert message.sender.email == Settings.EMAIL_SENDER
