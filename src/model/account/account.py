import re
import bcrypt
from enum import Enum
from email_validator import validate_email, EmailNotValidError
from uuid import UUID, uuid4
from pydantic import Field, BaseModel
from pydantic_core import PydanticCustomError
from datetime import datetime, UTC
from sdk.domain import BaseDomain
from settings import Settings


# Email domain of accounts registered through Telegram, which have no real
# address. ".invalid" is reserved (RFC 2606): nothing can ever be delivered to it.
TELEGRAM_EMAIL_DOMAIN = "telegram.invalid"


def telegram_placeholder_email(telegram_id: int) -> str:
    """The email stored for an account registered through Telegram."""
    return f"tg{telegram_id}@{TELEGRAM_EMAIL_DOMAIN}"


def trimmed_email(address: str) -> str:
    """The address without surrounding whitespace, lowercased; its format is not checked."""
    return address.strip().lower()


def is_deliverable_email(address: str | None) -> bool:
    """False for the placeholder address of a Telegram account (and for no address)."""
    return bool(address) and not trimmed_email(address).endswith(f"@{TELEGRAM_EMAIL_DOMAIN}")


# The domains whose mailboxes ignore the dots of the local part: x.y@ and xy@ are one mailbox.
DOTLESS_MAIL_DOMAINS = frozenset({"gmail.com", "googlemail.com"})


def mailbox_owner(address: str | None) -> str | None:
    """
    Who an address names, to tell one person's accounts from another's: the local part lowercased, without a
    ``+tag``, and without dots at gmail.com and googlemail.com. The domain is left out, so x@one.example and
    x@other.example name one person. None for a Telegram account's placeholder address (and for no address).
    """
    if not is_deliverable_email(address):
        return None
    local, _, domain = trimmed_email(address).rpartition("@")
    local = local.split("+", 1)[0]
    if domain in DOTLESS_MAIL_DOMAINS:
        local = local.replace(".", "")
    return local or None


def normalized_email(address: str) -> str:
    """The address trimmed, checked against the RFC and lowercased."""
    try:
        checked = validate_email(address.strip(), check_deliverability=False)  # The DNS check is sync and would block.
    except EmailNotValidError:
        raise PydanticCustomError("invalid_email", "Invalid email")
    return trimmed_email(checked.normalized)


PASSWORD_MIN_LENGTH = 8
# bcrypt hashes at most 72 bytes and refuses a longer password.
PASSWORD_MAX_BYTES = 72


def is_too_long_password(plain_password: str) -> bool:
    return len(plain_password.encode('utf-8')) > PASSWORD_MAX_BYTES


def new_password_must_fit(plain_password: str) -> str:
    """The password a user chooses, as a request field: too short or too long is a validation error."""
    if len(plain_password) < PASSWORD_MIN_LENGTH:
        raise PydanticCustomError("password_too_short", f"Password must be at least {PASSWORD_MIN_LENGTH} characters")
    if is_too_long_password(plain_password):
        raise PydanticCustomError("password_too_long", "Password is too long")
    return plain_password


# What Telegram allows in a deep-link start parameter (t.me/<bot>?start=<tag>):
# letters, digits, "_" and "-", up to 64 characters.
_SIGNUP_SOURCE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")


def valid_signup_source(tag: str | None) -> str | None:
    """The tag when it is a well-formed start parameter, otherwise None."""
    return tag if tag and _SIGNUP_SOURCE.fullmatch(tag) else None


class DevicePlatform(Enum):
    APPLE = "apple"
    GOOGLE = "google"


class LegalInfo(BaseModel):
    is_accepted_tos: bool = Field(default=False)
    is_accepted_privacy_policy: bool = Field(default=False)
    is_accepted_bandwidth_policy: bool = Field(default=False)

    @property
    def all_accepted(self) -> bool:
        """Every policy a connection needs has been accepted."""
        return self.is_accepted_tos and self.is_accepted_privacy_policy and self.is_accepted_bandwidth_policy

    def accept(self, tos: bool, privacy_policy: bool, bandwidth_policy: bool) -> list[str]:
        """Record the policies accepted now (an acceptance is never withdrawn); the flags that changed."""
        before: dict = self.model_dump()
        self.is_accepted_tos = self.is_accepted_tos or tos
        self.is_accepted_privacy_policy = self.is_accepted_privacy_policy or privacy_policy
        self.is_accepted_bandwidth_policy = self.is_accepted_bandwidth_policy or bandwidth_policy
        return [flag for flag, accepted in self.model_dump().items() if accepted != before[flag]]


class UserType(Enum):
    CUSTOMER = "customer"
    DEVELOPER = "developer"

    SYSTEM = "system"


class UserDevice(BaseDomain):
    device_id: str
    platform: DevicePlatform

    def __eq__(self, other: "UserDevice") -> bool:
        return all((
            self.device_id == other.device_id,
            self.platform == other.platform
        ))

    def is_apple(self) -> bool:
        return self.platform == DevicePlatform.APPLE

    def repr(self) -> str:
        return f"{self.platform.value}:\n{self.device_id}"


class ProfileTier(Enum):
    FREE = 0
    SUBSCRIPTION = 1
    CONSUMABLE_ACTIVE = 2

    THIRD = 3
    LIFETIME = 4


class UserPaymentTier(BaseModel):
    active_until: datetime | None = Field(default=None)
    tier: ProfileTier = Field(default=ProfileTier.FREE)
    access_level_id: str | None = Field(default=None)

    @property
    def is_premium(self) -> bool:
        if self.tier == ProfileTier.FREE:
            return False
        if self.active_until and self.active_until < datetime.now(UTC):
            return False
        return True

    @property
    def is_life_time(self) -> bool:
        return self.tier == ProfileTier.LIFETIME

    @property
    def has_active_subscription(self) -> bool:
        """A paid, time-limited subscription that has not run out, from any store."""
        return self.tier in (ProfileTier.SUBSCRIPTION, ProfileTier.THIRD) and self.is_premium

    @property
    def limited_traffic(self) -> bool:
        return all((
            not self.is_premium,
            not self.is_life_time
        ))


class UserAccount(BaseDomain):

    @classmethod
    def identity(cls) -> str:
        return "users"

    uuid: UUID
    email: str

    vapid_password: bytes
    firebase_uid: str | None = None
    telegram_id: int | None = Field(default=None, description="Telegram user id of the account's Telegram login")
    language_code: str | None = Field(default=None, description="Language Telegram reported; that of bot messages")
    signup_source: str | None = Field(
        default=None, description="The first start parameter the account entered with; written once",
    )
    first_name: str | None = None
    last_name: str | None = None

    joined_on: datetime = Field(default_factory=datetime.now)
    is_active: bool = Field(default=True)
    is_suspended: bool = Field(default=False)

    email_approved: bool = Field(default=False)
    waiting_for_approval: bool = Field(default=False)

    legal_info: LegalInfo

    type: UserType = Field(default=UserType.CUSTOMER, description="User type / permission level")

    tier: UserPaymentTier = Field(default_factory=UserPaymentTier)
    subscription_token: str | None = Field(
        default=None, description="Secret of the subscription URL (GET /v1/sub/<token>); None until first asked for",
    )
    devices: list[UserDevice] = Field(default_factory=list, description="Device Identification structs")

    def __eq__(self, other: "UserAccount") -> bool:
        return self.uuid == other.uuid

    @property
    def has_deliverable_email(self) -> bool:
        """False while the account only has its Telegram placeholder address."""
        return is_deliverable_email(self.email)

    def is_same_person_as(self, other: "UserAccount") -> bool:
        """
        The two accounts are one person's: they share a device (a push token the apps report), or their addresses
        name one person (``mailbox_owner``), whatever their domains.
        """
        devices: set[str] = {device.device_id for device in self.devices if device.device_id}
        if any(device.device_id in devices for device in other.devices):
            return True
        owner: str | None = mailbox_owner(self.email)
        return owner is not None and owner == mailbox_owner(other.email)

    @classmethod
    def new(
            cls,
            email: str,
            plain_password: str,
            is_accepted_tos: bool,
            is_accepted_privacy_policy: bool,
            must_complete_challenge: bool,
            uuid: UUID | None = None,
            device: UserDevice | None = None,
            user_type: UserType | None = None,
            firebase_uid: str | None = None,
            is_accepted_bandwidth_policy: bool = False,
            telegram_id: int | None = None,
            language_code: str | None = None,
            signup_source: str | None = None,
    ) -> "UserAccount":
        if is_too_long_password(plain_password):
            raise ValueError("Password length exceeded")
        if not uuid:
            uuid = uuid4()
        user = cls(
            uuid=uuid,
            email=email,
            vapid_password=cls.hash_password(plain_password),
            firebase_uid=firebase_uid,
            telegram_id=telegram_id,
            language_code=language_code,
            signup_source=signup_source,
            email_approved=True if not must_complete_challenge else False,
            waiting_for_approval=False if not must_complete_challenge else True,
            legal_info=LegalInfo(
                is_accepted_tos=is_accepted_tos,
                is_accepted_privacy_policy=is_accepted_privacy_policy,
                is_accepted_bandwidth_policy=is_accepted_bandwidth_policy
            ),
            type=UserType.CUSTOMER if user_type is None else user_type,
        )
        if device:
            user.devices.append(device)
        return user

    def is_valid_password(self, plain_password: str) -> bool:
        if is_too_long_password(plain_password):
            return False
        return bcrypt.checkpw(
            password=plain_password.encode('utf-8'),
            hashed_password=self.vapid_password
        )

    @classmethod
    def hash_password(cls, plain_password: str) -> bytes:
        return bcrypt.hashpw(
            password=plain_password.encode('utf-8'),
            salt=bcrypt.gensalt(rounds=12)  # # TODO review?
        )
