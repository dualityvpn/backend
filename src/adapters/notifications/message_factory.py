from enum import Enum
import pathlib
import aiofile
from .email_adapter import EmailMessage, EmailRecipient, HTMLContent
from settings import Settings

sender = EmailRecipient(name=Settings.PRODUCT_NAME, email=Settings.EMAIL_SENDER)


class TemplatePath(Enum):
    T_DEACTIVATE = "t_deactivate.html"
    T_WELCOME = "t_welcome.html"
    T_PASS_RESET = "t_pass_reset.html"
    T_PASS_RESET_APPROVE = "t_pass_reset_approve.html"
    T_PASS_CHANGED = "t_pass_changed.html"
    T_EMAIL_CHANGED = "t_email_changed.html"
    T_EMAIL_CHANGE_APPROVE = "t_email_change_approve.html"
    T_BANNED = "t_banned.html"
    T_TRAFFIC_LIMIT = "t_limited.html"


class MessageFactory:

    @classmethod
    async def read_template(cls, template: TemplatePath) -> str:
        base_path = pathlib.Path(Settings.SRC_ROOT)
        file = base_path.joinpath("adapters", "notifications", "templates", template.value)
        async with aiofile.async_open(str(file), mode="r", encoding="utf-8") as f:
            data = await f.read()
            return data

    async def welcome(self, address: str, activation_link: str) -> EmailMessage:
        raw_html = await self.read_template(TemplatePath.T_WELCOME)
        raw_html = raw_html.replace("{{activation_link}}", activation_link)
        return EmailMessage(
            subject="Welcome to our service, please confirm your email",
            sender=sender,
            recipients=[EmailRecipient(
                name=address,
                email=address
            )],
            html=HTMLContent(raw=raw_html),
        )

    async def email_change_approve(self, address: str, new_address: str, approval_link: str) -> EmailMessage:
        raw_html = await self.read_template(TemplatePath.T_EMAIL_CHANGE_APPROVE)
        raw_html = raw_html.replace("{{new_address}}", new_address)
        raw_html = raw_html.replace("{{activation_link}}", approval_link)
        return EmailMessage(
            subject="Approve the change of your email",
            sender=sender,
            recipients=[EmailRecipient(
                name=address,
                email=address
            )],
            html=HTMLContent(raw=raw_html),
        )

    async def email_changed(self, address: str):
        raw_html = await self.read_template(TemplatePath.T_EMAIL_CHANGED)
        raw_html = raw_html.replace("{{username}}", address.split("@")[0])
        raw_html = raw_html.replace("{{new_address}}", address)
        return EmailMessage(
            subject="Your email changed",
            sender=sender,
            recipients=[EmailRecipient(
                name='VPN',
                email=address
            )],
            html=HTMLContent(raw=raw_html),
        )

    async def account_deactivated(self, address):
        raw_html = await self.read_template(TemplatePath.T_DEACTIVATE)
        raw_html = raw_html.replace("{{username}}", address.split("@")[0])
        return EmailMessage(
            subject="Account deleted",
            sender=sender,
            recipients=[EmailRecipient(
                name=address,
                email=address
            )],
            html=HTMLContent(raw=raw_html),
        )

    async def password_changed(self, address):
        raw_html = await self.read_template(TemplatePath.T_PASS_CHANGED)
        return EmailMessage(
            subject="Your password changed",
            sender=sender,
            recipients=[EmailRecipient(
                name='VPN',
                email=address
            )],
            html=HTMLContent(raw=raw_html),
        )

    async def password_reset_approve(self, address: str, approval_link: str) -> EmailMessage:
        raw_html = await self.read_template(TemplatePath.T_PASS_RESET_APPROVE)
        raw_html = raw_html.replace("{{activation_link}}", approval_link)
        return EmailMessage(
            subject="Confirm the reset of your password",
            sender=sender,
            recipients=[EmailRecipient(
                name=address,
                email=address
            )],
            html=HTMLContent(raw=raw_html),
        )

    async def password_reset(self, address: str, username: str, password: str):
        raw_html = await self.read_template(TemplatePath.T_PASS_RESET)
        password = password.strip()
        raw_html = raw_html.replace("{{new_password}}", password)
        return EmailMessage(
            subject="Your password was reset",
            sender=sender,
            recipients=[EmailRecipient(
                name=address,
                email=address
            )],
            html=HTMLContent(raw=raw_html),    # noqa
        )

    async def user_suspended(self, address: str) -> EmailMessage:
        raw_html = await self.read_template(TemplatePath.T_BANNED)
        raw_html = raw_html.replace("{{username}}", address.split("@")[0])
        return EmailMessage(
            subject="Your account is suspended",
            sender=sender,
            recipients=[EmailRecipient(
                name=address,
                email=address
            )],
            html=HTMLContent(raw=raw_html),
        )

    async def user_limited(self, address: str) -> EmailMessage:
        raw_html = await self.read_template(TemplatePath.T_TRAFFIC_LIMIT)
        raw_html = raw_html.replace("{{username}}", address.split("@")[0])
        return EmailMessage(
            subject="Your account is suspended",
            sender=sender,
            recipients=[EmailRecipient(
                name=address,
                email=address
            )],
            html=HTMLContent(raw=raw_html),
        )
