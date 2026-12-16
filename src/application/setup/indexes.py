"""The MongoDB indexes this service depends on, created in the background at every start (never fatal)."""
import logging
from dataclasses import dataclass, field

from pymongo.errors import OperationFailure

from adapters.telegram.alert import alert
from sdk.storage import get_db_gateway
from settings import Settings

logger = logging.getLogger(__name__)

# MongoDB error codes of a drop that finds nothing to drop.
INDEX_NOT_FOUND = 27
NAMESPACE_NOT_FOUND = 26
# MongoDB error code of a unique index that finds duplicate values.
DUPLICATE_KEY = 11000


@dataclass(frozen=True)
class Index:
    collection: str
    name: str
    keys: tuple[tuple[str, int], ...]
    options: dict = field(default_factory=dict)


INDEXES: list[Index] = [
    # One active account per Telegram user, and the lookup of every Telegram
    # login. Partial, not sparse: every account stores the field (null when it
    # has no Telegram identity), and a deactivated account keeps its id.
    Index(
        collection="users",
        name="telegram_id_unique",
        keys=(("telegram_id", 1),),
        options={"unique": True, "partialFilterExpression": {"telegram_id": {"$gt": 0}, "is_active": True}},
    ),
    # Every fetch of a subscription URL looks its account up by the token.
    Index(
        collection="users",
        name="subscription_token_unique",
        keys=(("subscription_token", 1),),
        options={"unique": True, "partialFilterExpression": {"subscription_token": {"$gt": ""}}},
    ),
    # One record per Telegram charge: the backstop of the grant's idempotency.
    Index(
        collection="telegram_stars_payments",
        name="charge_id_unique",
        keys=(("telegram_payment_charge_id", 1),),
        options={"unique": True},
    ),
    # A user's applied charges (precheck: is the subscription a Stars one).
    Index(collection="telegram_stars_payments", name="user_status", keys=(("user_id", 1), ("status", 1))),
    # The charges of one Telegram Stars subscription (payer and invoice payload):
    # its renewals, its cancellation.
    Index(
        collection="telegram_stars_payments",
        name="subscription",
        keys=(("telegram_id", 1), ("invoice_payload", 1)),
    ),
    # One record per Adapty webhook (deduplication): a webhook is its
    # profile_event_id and its type, several types share one profile_event_id.
    Index(
        collection="adapty_processed_events",
        name="webhook_unique",
        keys=(("event_id", 1), ("user_id", 1), ("event_type", 1)),
        options={"unique": True},
    ),
    # One voucher per key: a key redeemed by its text finds one voucher.
    Index(collection="voucher_keys", name="key_unique", keys=(("key", 1),), options={"unique": True}),
    # A batch's keys by status (its counts, its revocation).
    Index(collection="voucher_keys", name="batch_status", keys=(("batch_id", 1), ("status", 1))),
    Index(collection="voucher_batches", name="batch_id_unique", keys=(("batch_id", 1),), options={"unique": True}),
    # The batches given to a partner, for the cabinet's keys.
    Index(collection="voucher_batches", name="batch_partner", keys=(("partner_campaign_id", 1),)),
    # One payment per method and provider's id: a callback reported again finds the same payment.
    Index(
        collection="external_payments",
        name="method_payment_unique",
        keys=(("method_id", 1), ("external_id", 1)),
        options={"unique": True},
    ),
    # A payment by the transaction Adapty knows it under (its webhook's purchase).
    Index(collection="external_payments", name="adapty_transaction", keys=(("adapty_transaction_id", 1),)),
    # The sweep of charges that stayed PENDING.
    Index(
        collection="telegram_stars_payments",
        name="status_created",
        keys=(("status", 1), ("created_ts", 1)),
    ),
    # One partner entry of each kind per store transaction: a retried Adapty webhook records nothing more.
    Index(
        collection="partner_sales",
        name="transaction_kind_unique",
        keys=(("transaction_id", 1), ("kind", 1)),
        options={"unique": True},
    ),
    # One number per payment of an account in a campaign: two payments at once do not both get it. A payment
    # without net revenue has no number.
    Index(
        collection="partner_sales",
        name="account_payment_unique",
        keys=(("campaign_id", 1), ("user_id", 1), ("kind", 1), ("payment_number", 1)),
        options={"unique": True, "partialFilterExpression": {"payment_number": {"$gt": 0}}},
    ),
    # One premium trial (a partner's code or a person's referral code) per account, ever; one per Adapty
    # transaction; one per device: of two accounts on one device at once, one gets it. Partial: accounts without a
    # device do not collide.
    Index(collection="partner_premium_trials", name="premium_trial_user_unique", keys=(("user_id", 1),),
          options={"unique": True}),
    Index(collection="partner_premium_trials", name="premium_trial_transaction_unique",
          keys=(("transaction_id", 1),), options={"unique": True}),
    Index(collection="partner_premium_trials", name="premium_trial_device_unique", keys=(("device_ids", 1),),
          options={"unique": True, "partialFilterExpression": {"device_ids": {"$gt": ""}}}),
    # A referred account's reward awaiting its first paid purchase; a referrer's rewards earned in a year (the cap).
    Index(collection="deferred_referrer_rewards", name="deferred_reward_referred_status",
          keys=(("referred_id", 1), ("status", 1))),
    Index(collection="deferred_referrer_rewards", name="deferred_reward_referrer_year",
          keys=(("referrer_id", 1), ("earned_year", 1))),
    Index(collection="deferred_referrer_rewards", name="deferred_reward_transaction", keys=(("transaction_id", 1),)),
    # One attribution per account, decided at its first paid purchase.
    Index(collection="partner_accounts", name="user_id_unique", keys=(("user_id", 1),), options={"unique": True}),
    # One account per partner campaign, one partner campaign per account, and per Telegram login. Partial: a
    # campaign bound in the bot before partners were accounts has no account yet, and an account without a
    # Telegram login has no Telegram id; neither may collide with another such campaign.
    Index(collection="partners", name="partner_campaign_unique", keys=(("campaign_id", 1),),
          options={"unique": True}),
    Index(collection="partners", name="partner_user_unique", keys=(("user_id", 1),),
          options={"unique": True, "partialFilterExpression": {"user_id": {"$gt": ""}}}),
    Index(collection="partners", name="partner_telegram_id_unique", keys=(("telegram_id", 1),),
          options={"unique": True, "partialFilterExpression": {"telegram_id": {"$gt": 0}}}),
    # The acceptances of the Partner Terms of an account, by version (the cabinet asks whether it accepted the
    # current one).
    Index(collection="partner_terms_acceptances", name="terms_acceptance_user_version",
          keys=(("user_id", 1), ("terms_version", 1))),
    # An invite is found by its token's hash.
    Index(collection="partner_invites", name="invite_token_unique", keys=(("token_hash", 1),),
          options={"unique": True}),
    # A payout by its id; a campaign's payouts; at most one open request per campaign, so two requests at once do
    # not both pass.
    Index(collection="partner_payouts", name="payout_uuid_unique", keys=(("uuid", 1),), options={"unique": True}),
    Index(collection="partner_payouts", name="payout_campaign", keys=(("campaign_id", 1), ("requested_ts", 1))),
    Index(
        collection="partner_payouts",
        name="payout_open_unique",
        keys=(("campaign_id", 1),),
        options={"unique": True, "partialFilterExpression": {"status": "requested"}},
    ),
    # A partner's tracked links: a slug once per campaign; an account counted once per campaign, for the link it
    # entered the code through.
    Index(collection="partner_links", name="partner_link_slug_unique", keys=(("campaign_id", 1), ("slug", 1)),
          options={"unique": True}),
    Index(collection="partner_link_entries", name="partner_link_entry_unique",
          keys=(("campaign_id", 1), ("user_id", 1)), options={"unique": True}),
    # The sales and refunds of a report period.
    Index(collection="partner_sales", name="occurred_ts", keys=(("occurred_ts", 1),)),
    # An account's code entries: every purchase webhook looks for the promo code entries of its account.
    Index(collection="referral_records", name="referred_code_type", keys=(("referred_id", 1), ("code_type", 1))),
    # One referral or promo code per code string: a code applied by its text finds one code.
    # Codes are stored uppercase. Not built (MONGO_INDEX_NOT_CREATED) while duplicates exist.
    Index(
        collection="referral_codes",
        name="code_unique",
        keys=(("code", 1),),
        options={"unique": True},
    ),
]


# Indexes that must not exist: dropped at start-up when they do.
OBSOLETE_INDEXES: list[Index] = [
    Index(collection="adapty_processed_events", name="event_id_1_user_id_1", keys=(("event_id", 1), ("user_id", 1))),
    # The operator-confirmed wallets read from Chatwoot, replaced by the wallet a partner sets in the customer bot.
    Index(collection="partner_wallets", name="campaign_id_unique", keys=(("campaign_id", 1),)),
    # One partner per Telegram id over every campaign, null included: replaced by partner_telegram_id_unique, partial,
    # once partners without a Telegram login (signed up on the site) came.
    Index(collection="partners", name="partner_telegram_unique", keys=(("telegram_id", 1),)),
    # The trials given on a device, replaced by premium_trial_device_unique: one per device.
    Index(collection="partner_premium_trials", name="premium_trial_device", keys=(("device_ids", 1),)),
]


def is_nothing_to_drop(error: Exception) -> bool:
    return isinstance(error, OperationFailure) and error.code in (INDEX_NOT_FOUND, NAMESPACE_NOT_FOUND)


def failure_text(error: Exception) -> str:
    """What an alert says of a failed build. A duplicate key error quotes the duplicated value
    (a code, a token, a Telegram id), so of it only the reason is kept."""
    if isinstance(error, OperationFailure) and error.code == DUPLICATE_KEY:
        return "E11000 duplicate key: the collection holds duplicate values of the indexed fields"
    return str(error)


async def drop_obsolete_indexes(database) -> None:
    """Drop each obsolete index by its name: an index that replaces it may have the same keys."""
    for index in OBSOLETE_INDEXES:
        try:
            await database[index.collection].drop_index(index.name)
        except Exception as e:  # noqa
            if not is_nothing_to_drop(e):
                logger.error("obsolete index %s.%s NOT dropped: %s: %s", index.collection, index.name,
                             type(e).__name__, e)
            continue
        logger.warning("obsolete index dropped: %s.%s", index.collection, index.name)


async def ensure_indexes() -> dict[str, bool]:
    """Drop the obsolete indexes, create the missing ones; index name -> whether it exists now."""
    database = get_db_gateway(**Settings.MONGO_DATABASE)
    await drop_obsolete_indexes(database)
    result: dict[str, bool] = {}
    for index in INDEXES:
        try:
            await database[index.collection].create_index(list(index.keys), name=index.name, **index.options)
            result[index.name] = True
        except Exception as e:  # noqa
            result[index.name] = False
            await alert(logger, "MONGO_INDEX_NOT_CREATED", f"{index.collection}.{index.name} ({type(e).__name__})",
                        error=failure_text(e))
    logger.info("indexes ensured: %s", result)
    return result
