"""Accounts for tests and the in-memory stores that hold them."""
import copy
from datetime import datetime, timezone
from uuid import uuid4

from model.account.account import LegalInfo, ProfileTier, UserAccount, UserPaymentTier


class Accounts:
    """Builds the accounts the tests start from."""

    EMAIL = "owner@example.com"
    PASSWORD = "Current-pass-1"

    @staticmethod
    def with_tier(
        tier: ProfileTier = ProfileTier.FREE,
        active_until: datetime | None = None,
        access_level_id: str | None = None,
        uuid=None,
        is_suspended: bool = False,
    ) -> UserAccount:
        """An account as it is stored, on the given payment tier."""
        return UserAccount(
            uuid=uuid or uuid4(),
            email="t@example.com",
            firebase_uid=None,
            joined_on=datetime.now(timezone.utc),
            is_active=True,
            is_suspended=is_suspended,
            tier=UserPaymentTier(tier=tier, active_until=active_until, access_level_id=access_level_id),
            devices=[],
            vapid_password=b"x",
            legal_info=LegalInfo(
                is_accepted_tos=True, is_accepted_privacy_policy=True, is_accepted_bandwidth_policy=True
            ),
        )

    @classmethod
    def registered(
        cls,
        email: str = EMAIL,
        password: str = PASSWORD,
        firebase_uid: str | None = None,
        must_complete_challenge: bool = False,
    ) -> UserAccount:
        """An account as sign-up makes it: an e-mail and a password, both policies accepted."""
        return UserAccount.new(
            email=email,
            plain_password=password,
            is_accepted_tos=True,
            is_accepted_privacy_policy=True,
            must_complete_challenge=must_complete_challenge,
            firebase_uid=firebase_uid,
        )


class FakeUserStore:
    """Mimics MongoRepository for UserAccount with faithful Mongo semantics:

    - documents are stored in their *serialized* form (ints for enums, ISO strings
      for datetimes) exactly like the real repo (`item.serialize()`),
    - `get_single` deserializes a fresh, independent copy (`model_validate`),
    - `update` with no `$set` does a full `replace_one`,
    - `update` with `{"$set": {...}}` applies a dotted-path field merge (`update_one`).

    The serialize/deserialize round-trip is what surfaces format bugs in $set values.
    """

    def __init__(self, user: UserAccount):
        self.doc = user.serialize()
        self.writes = 0

    async def get_single(self, spec=None, sort=None):
        return UserAccount.model_validate(copy.deepcopy(self.doc))

    async def update(self, item, spec, upsert=True, custom_update_set=None):
        self.writes += 1
        if custom_update_set is None or not custom_update_set.get("$set"):
            self.doc = item.serialize()
            return
        self.apply_set(custom_update_set["$set"])

    async def update_custom(self, spec, custom_update_set):
        """update_many: the ``$set`` is applied only when the document matches every condition of ``spec``."""
        if not self.matches(spec):
            return
        self.writes += 1
        self.apply_set(custom_update_set["$set"])

    def matches(self, spec) -> bool:
        conditions: dict = {}
        for condition in spec.build_query()["$and"]:
            conditions.update(condition)
        return all(self.value_at(dotted) == expected for dotted, expected in conditions.items())

    def value_at(self, dotted: str):
        value = self.doc
        for part in dotted.split("."):
            value = value.get(part) if isinstance(value, dict) else None
        return value

    def apply_set(self, changes: dict) -> None:
        for dotted, value in changes.items():
            target = self.doc
            parts = dotted.split(".")
            for part in parts[:-1]:
                target = target[part]
            target[parts[-1]] = value


class FakeAccountStore(FakeUserStore):
    """FakeUserStore that can be empty, takes a new account, and gives the stored one."""

    async def get_single(self, spec=None, sort=None):
        if self.doc is None:
            return None
        return await super().get_single(spec=spec, sort=sort)

    async def create(self, item):
        self.doc = item.serialize()
        self.writes += 1

    @property
    def user(self) -> UserAccount:
        return UserAccount.model_validate(copy.deepcopy(self.doc))
