import asyncio
from pydantic import BaseModel, Field
from pystmark import (
    Message,
    send,
    # send_with_template,
    # send_batch,
    # send_batch_with_templates,
    # UnauthorizedError
)


class EmailRecipient(BaseModel):
    name: str | None = Field(default=None)
    email: str


class HTMLContent(BaseModel):
    raw: str


class TemplateData(BaseModel):
    user_name: str


class EmailMessage(BaseModel):
    subject: str
    sender: EmailRecipient
    recipients: list[EmailRecipient] | None = Field(default=None)
    html: HTMLContent
    # FUTURE
    data: TemplateData | None = None

    def add_recipients(self, recipients: list[EmailRecipient]):
        self.recipients = recipients


class MailAdapter:

    def __init__(self, api_key: str):
        self.api_key = api_key

    async def _send(self, message: EmailMessage):
        message = Message(
            sender=message.sender.email,
            to=message.recipients[0].email,
            subject=message.subject,
            html=message.html.raw,
        )
        loop = asyncio.get_running_loop()
        result = await loop.run_in_executor(None, send, message, self.api_key)
        return result

    async def send(self, message: EmailMessage):
        await self._send(message)
