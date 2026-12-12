# Voucher keys

A reseller buys a batch of one-time activation keys wholesale and sells them on. Whoever buys a key
redeems it in a Duality app and gets the subscription of the key's product for its period
(1, 6 or 12 months, as the catalogue gives it). Read from the code of this repository:
`src/model/voucher/`, `src/usecases/api/voucher/`, `src/usecases/api/admin/vouchers/`.

## Keys and batches

| Collection | One document per | Fields |
|---|---|---|
| `voucher_batches` | batch | `batch_id`, `reseller`, `product_id`, `count`, `wholesale_price`, `wholesale_currency`, `created_at`, `note`, `partner_campaign_id`, `partner_assigned_at` (the partner the batch is given to, docs/PARTNERS.md "Keys from the operator") |
| `voucher_keys` | key | `uuid`, `key`, `product_id`, `batch_id`, `reseller`, `wholesale_price`, `wholesale_currency`, `status`, `created_at`, `redeemed_at`, `redeemed_by`, `access_until` |

- **Key.** 16 symbols from `ABCDEFGHJKLMNPQRSTUVWXYZ23456789` (no 0/O, no 1/I), drawn with
  `secrets` (80 random bits), printed as `XXXX-XXXX-XXXX-XXXX`. Stored upper case without dashes;
  a typed key is normalised the same way (case, dashes and spaces do not matter) and looked up by
  exact match. Unique index `voucher_keys.key_unique`.
- **Product.** A config product id (`product_id`) of a subscription the catalogue sells as it is
  sold: duality-config's `ProductCatalog.get_voucher_products()` (`usecases/api/voucher/products.py`).
  Data packs, manual grants and test-mode copies are refused. The period comes from the catalogue
  when the key is redeemed.
- **Wholesale price.** What the reseller pays for **one key** (`wholesale_price`, a decimal with at
  most 2 places, > 0; `wholesale_currency`, ISO 4217, `USD` unless given). Required when a batch is
  made; copied onto each key.
- **Reseller.** A label the operator chooses: letters, digits, `_`, `-`, `.`, up to 64 characters.
  It is an id, not a name or a contact: no personal data goes in it.
- **Status.** `active` → `redeemed` (once, by one account) or `active` → `revoked`. A redeemed key
  is never revoked here: the subscription it gave is taken back, if ever, in Adapty.
- The keys of a batch are in the answer that makes it and nowhere else afterwards: no endpoint or
  command lists them again, and no log line holds one (logs name a key by its `uuid`).

## Redeeming

`POST /v1/voucher/redeem` with a user token (scope `profile_read`, as `/v1/referral/apply`), body
`{"key": "XXXX-XXXX-XXXX-XXXX"}`.

1. The typed key is normalised; what cannot be a key is `404` without a lookup.
2. The account must hold no subscription: one that runs from any store (`UserPaymentTier.has_active_subscription`,
   the rule a Telegram Stars purchase is refused by too) or lifetime access. Otherwise `409` (15008) and
   the key is not touched: it stays `active`, so it can be redeemed after the subscription ends (or by
   someone else).
3. `active` → `redeemed` with `redeemed_by` and `redeemed_at`, in one conditional write
   (`MongoRepository.update_matching`: only while the key is still `active`). Of two redemptions
   of one key at the same moment one wins; the other gets `409`.
4. The subscription is given (below). If that fails, the key goes back to `active` (only while it
   is still this redemption) and the error is returned: the key can be redeemed again.
5. `access_until` (the end of the subscription) is kept on the key and returned with the product,
   its access level and its period.

| Answer | When |
|---|---|
| `200` | Redeemed: `product_id`, `access_level`, `period_months`, `access_until` |
| `404` (15001) | Unknown, mistyped or revoked key (one answer, so a guess learns nothing) |
| `409` (15002) | Redeemed before |
| `409` (15004) | The key's product is no longer a subscription of the catalogue; the key stays active |
| `409` (15008) | The account already has an active subscription or lifetime access; the key stays active |
| `404` | No active account for the token |
| `4xx` / `503` (Adapty's error) | Adapty refused the transaction or could not be reached; the key stays active |
| `429` | Over the limit: `RATE_LIMIT_VOUCHER_REDEEM_REQUESTS` (10) attempts per account per `RATE_LIMIT_VOUCHER_REDEEM_WINDOW` (3600 s), always on whatever `RATE_LIMIT_ENABLED` says; refused when the counter (Redis) cannot be reached |

### Granting

A voucher is a purchase made outside the app stores, so it reaches Adapty like a Telegram Stars
charge: `register_external_purchase` (`usecases/api/subscription/adapty_purchase.py`) as one
**non-renewing** period of a subscription of the custom store `voucher` (duality-config
`Store.VOUCHER`, from 4.1.0), and Adapty's webhook writes the tier. `AdaptyVoucherGrant(Store.VOUCHER)`
(`usecases/api/voucher/grant.py`, `voucher_grant()`) does that, through `register_custom_store_period`
(`adapty_purchase.py`), which a partner's premium trial uses too (docs/PARTNERS.md, "The follower's premium
trial"; its transaction id is `partner-trial-<account id hex>`, never a voucher's):

| Adapty field | Value |
|---|---|
| `store` | `voucher` |
| `store_product_id` | the product's custom store id, `stores.customStore` (as for Stars) |
| `store_transaction_id`, `original_transaction_id` | the key's `uuid` as 32 hex digits (`voucher_transaction_id`), never the key |
| `purchased_at` | the redemption |
| `expires_at` | the redemption plus the product's `period_months` calendar months |
| `renew_status` | false |
| `price` | `voucher.reportedPrice` / `reportedCurrency` of the catalogue's `plans.json` |

The webhook (`adapty_v2/events/external_stores.py`): `voucher` is one of `EXTERNAL_STORES`, so its
events are handled as a custom-store purchase (an account's longer or higher subscription is not
overwritten; its expiry or refund ends the tier only while it is still this purchase). The product
of an event resolves by `(custom store id, voucher)` in the catalogue. `recorded_purchase` finds a
voucher by the transaction id (its `uuid`, while the key is `redeemed`) and gives its product's
access level and `access_until`.

Needs, before it works in production: duality-config `v5.0.0` (pinned here), and in the Adapty
dashboard a custom store `voucher` with each subscription product under its custom store id.
Without the store Adapty refuses the transaction (`4xx`) and the key stays active.

## Operating

Admin API, basic auth with `MANAGEMENT_USER` / `MANAGEMENT_PASSWORD`, `admin_rate_limiter`:

| Action | Request |
|---|---|
| Make a batch (the keys are in the answer only) | `POST /v1/admin/voucher/batch` `{"product_id", "count" (1..1000), "reseller", "wholesale_price" (one key, e.g. "4.50"), "wholesale_currency"? ("USD"), "note"?}` |
| Batches with their wholesale price and active / redeemed / revoked counts | `GET /v1/admin/voucher/batch/list` |
| Revoke the keys of a batch not redeemed yet | `POST /v1/admin/voucher/batch/{batch_id}/revoke` |
| Revoke one key not redeemed yet | `POST /v1/admin/voucher/key/revoke` `{"key"}` (in the body: a path would put the key in access logs) |

Operator bot (`TELEGRAM_SUPER_USERS` only, `src/adapters/telegram/handlers/voucher.py`):

| Command | What it does |
|---|---|
| `/voucher_batch <product> <count> <reseller> <wholesale_usd>` | Makes a batch at `wholesale_usd` a key (USD, e.g. `4.50`); the keys come back as a `.txt` document, one per line, never as message text. Without its arguments: the usage and the products a voucher can be |
| `/voucher_stats` | Every batch: date, reseller, product, active / redeemed / revoked of the count, price of a key, batch id prefix |

## One field for every code

The apps have one "Enter a code" field. `POST /v1/code/redeem` with a user token, body
`{"code": "..."}`, redeems what was typed as the kind whose form it has, without a lookup
(`src/usecases/api/code/`):

| Typed | Kind | Redeemed by | Stored in |
|---|---|---|---|
| 16 symbols of the key alphabet (dashes, spaces, case aside) | `voucher` | `RedeemVoucherUseCase` | `voucher_keys` |
| Anything else | `referral` (a referral or promo code) | `ApplyReferralCodeUseCase` | `referral_codes` |

Each kind is a `RedeemableCode` (`claims(typed)`, `redeem(user_id, typed)`); a new kind is one more
class in `code_kinds()`, and the use cases and storage of each stay its own. The answer is
`{"redeemed": {"kind": "voucher" | "referral", ...}}` with the fields `/v1/voucher/redeem` or
`/v1/referral/apply` answer, and a refusal is theirs (same status and error code). Attempts count
against the voucher limit of the account (`RATE_LIMIT_VOUCHER_REDEEM_*`), one counter for both
endpoints. A promo code that has the form of a voucher key would be redeemed as a key: promo codes
are not made in that form.

## Clients

Not built here. Each app's "Enter a code" field sends what was typed to `POST /v1/code/redeem`
(above) and, for a voucher, shows the plan and `access_until`, or the error of the table above
(iOS, Flutter, the Telegram Mini App); for `409` 15008, that the key can be redeemed once the
current subscription ends. After a `200` the tier is written by the Adapty webhook,
so a client refreshes the profile (or the Adapty profile) rather than trusting the answer alone.
