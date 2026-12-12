# Telegram bot + Mini App: backend

What `user-api` provides for selling Duality VPN through the customer Telegram
bot and its Mini App. There is no separate bot program: Telegram posts the
bot's updates to user-api (`POST /v1/telegram/webhook`). The Mini App is the
website opened inside Telegram; it talks to the endpoints below with the access
token it gets from the Telegram login. Nothing here is one of the admin bots in
`src/adapters/telegram/` (herald, officer).

## Accounts

A Telegram user is an ordinary Duality account (`users` collection) with the
free tier, the same as an account registered in the apps.

| Field | Meaning |
| --- | --- |
| `telegram_id` | Telegram user id. `null` on accounts without a Telegram identity. |
| `language_code` | Language Telegram reported (`ru`, `en`, ...); language of bot messages to the user. |
| `email` | `tg<telegram_id>@telegram.invalid` until the user sets a real one. |
| `signup_source` | The first start parameter the account entered with (channel, post or referrer tag). `null` when there was none. Written once. |

**Acquisition source.** Every entry into the bot or the Mini App can carry a
start parameter (`https://t.me/<bot>?start=<tag>`, or `startapp=<tag>` for the
Mini App). The first one seen for an account is stored in `users.signup_source`
and never replaced: it is set when the account is created, or on a later entry
if the account still has none, and the write matches only a document whose
field is empty. It comes from the bot's `/start <tag>` (the webhook reads it from
the message Telegram delivered) or from the Mini App's signed `initData`
(`start_param`); the login endpoint has no body field for it, so it cannot be
made up by a client. A tag must be what
Telegram allows in a start parameter, `[A-Za-z0-9_-]{1,64}`; anything else is
ignored without an error (the account is still created or found). No endpoint
returns it: it is marketing data about the account, not the user's data to see
(it is in the database and in the herald channel's sign-up message). No index:
nothing looks accounts up by it.

**Email.** The account model requires an email, and the address is read in many
places (profile response, admin tools, logs). Instead of making it optional
everywhere, a Telegram account stores a placeholder in the reserved `.invalid`
domain (RFC 2606), which cannot receive mail. Such accounts are told apart by
`telegram_id` being set and by `UserAccount.has_deliverable_email` being false
(`GET /v1/profile` returns `has_email` and `telegram_id`). Email never goes to a
placeholder: `SendEmailEvent.raise_background`, the one function every email is
queued through, drops it, and the worker checks again before sending. If the user
later sets a real address (`PATCH /v1/profile/settings/email`, approved from the link
the bot sends) the account becomes an account with both identities.

**Sign-up switch.** `SIGNUP_ENABLED` gates the email sign-up form only
(`SignUpUseCase`). Telegram accounts are created regardless of it, like Firebase
accounts.

**Policies.** Nothing marks the terms as accepted on its own. The client sends
`is_accepted_tos`, `is_accepted_privacy_policy`, `is_accepted_bandwidth_policy`;
a flag sent as `true` is stored, `false` or omitted changes nothing (an
acceptance is never withdrawn by a later request). `POST /v1/profile/acceptPolicy`
works for these accounts as for any other. VPN config
is refused until all three are accepted, as for app users.

**Paid time does not follow a returning user.** Stars time is an Adapty access
level of the account that paid (Adapty's customer is the account id). A user who
deletes the account and comes back gets a new account without it; support moves
it by hand when asked.

**Deactivation and coming back.** `DELETE /v1/profile` deactivates the account;
`telegram_id` stays on the dead document. Lookups and the unique index only see
active accounts, so the same Telegram user can log in again and gets a *new*
account: the deletion is real (new id, nothing of the old account is revived).
Because the dead account is still found by its `telegram_id`, the new one is
known to be a returning user and does not get a second welcome package; the
recurring default allowance applies as for anyone.

**The placeholder domain is reserved.** `@telegram.invalid` is refused by email
sign-up and by the change-email endpoint, and password restore does nothing for
such an address, so nobody can take a Telegram account's address or act on it.

## The bot (webhook)

`POST /v1/telegram/webhook` is called by Telegram only. It is authenticated by
the `X-Telegram-Bot-Api-Secret-Token` header, which Telegram sends with every
update once the webhook was registered with that secret; it is compared in
constant time with `TELEGRAM_WEBHOOK_SECRET`. While that setting is empty every
request is refused (401). No user token, admin credential or other header is
accepted there.

The bot has no conversation state. What it does per update
(`src/usecases/api/telegram_bot/webhook.py`):

| Update | What happens | Answer |
| --- | --- | --- |
| `message` with `/start` or `/start <tag>` (also `/start@<bot>`), private chat | The sender's account is found or created (`EnsureTelegramAccountUseCase`, the same find-or-create as the login; no policy is accepted for the user). `<tag>` is recorded as the account's source (write-once). Reply: a short welcome (en, es, pt, ru) with a `web_app` button opening `TELEGRAM_MINI_APP_URL`, then the website button (below). | 200 |
| `/terms`, `/support`, `/paysupport` (Telegram's Stars payment rules ask for them) | `/terms`: links to the site's Terms of Service, Privacy Policy and Bandwidth Policy (`TELEGRAM_SITE_URL/<en, es, pt or ru>/legal/{tos,privacy,bandwidth}`). `/support`: `TELEGRAM_SUPPORT_EMAIL`, with the button. `/paysupport`: email that address with the Telegram username and the payment date; refunds come back as Stars, with the website button. No account is created. | 200 |
| `/start <code>` | As `/start <tag>`, and when `<tag>` has the form of a promo or referral code (`[A-Za-z0-9_-]{3,50}`, not a voucher key) it is also entered for the account with the "Enter a code" use case (`RedeemCodeUseCase`). Applied: a message "Code X is applied" before the welcome. Refused (no such code, the account's own, used already) or not of that form: only logged, the welcome as usual. A partner's share link (`/r/<code>` on the site) opens the bot this way ([`PARTNERS.md`](PARTNERS.md), "Self-signup"). | 200 |
| `/start partner` | Self-signup, as the site's partner cabinet does it: the sender's account is found or created without a source, then the account becomes a partner with a code of its own (`SignUpPartnerUseCase`), or is told the one it has. Reply: a text without buttons with the code, the share link and the partner commands ([`PARTNERS.md`](PARTNERS.md), "Self-signup"); while the sender has not accepted the catalogue's Partner Terms, the terms link and an "I accept" button instead, nothing made. | 200 |
| `callback_query` with `partner_terms:<version>` | The "I accept the Partner Terms" button: answered with `answerCallbackQuery`, then the sender's account signs up with the acceptance recorded (or, a partner already, has it recorded) ([`PARTNERS.md`](PARTNERS.md), "The Partner Terms"). Any other button: only answered. | 200 |
| `/plans`, and `callback_query` with `plans`, `plans:<product>`, `plans:<product>:<method>`, `plans:support` | The plans sold with the catalogue's payment methods outside Stars (see "Payment methods outside Stars"): `/plans` and `plans` list the products as buttons; a product shows a "💳 Pay <price> · <method>" button per method (💳 for every method) that prices it, and Back; a method's button, for the sender's account (ensured), answers the payment link of a method a provider takes, or, without a provider, "temporarily unavailable" with a support button (`plans:support`, the `/support` reply) and Back. A catalogue without methods: a text without buttons. Every answer is a new message. | 200 |
| `/start partner_<token>` | A partner invite: the sender's account is found or created without a source, then the invite binds its campaign to the sender's account (`AcceptPartnerInviteUseCase`). Reply: a text without buttons ([`PARTNERS.md`](PARTNERS.md), "Binding"). | 200 |
| `/partner`, `/partner_wallet <address>`, `/partner_payout` | The sender's account's partner campaign and balance, payout wallet and payout request: the use cases of the site's partner cabinet ([`PARTNERS.md`](PARTNERS.md), "Commands"). The account is found or created first; a campaign bound to the sender's Telegram id before partners were accounts is claimed by it. Reply: a text without buttons. | 200 |
| `subscription` (`BotSubscriptionUpdated`) | The renewal of a Stars subscription was cancelled, re-enabled, or its payment failed: sent to Adapty (see "Renewal changes"). | 200; 503 when Adapty failed (Telegram delivers it again) |
| any other `message` in a private chat | Reply: a short text with the same button. No account is created. | 200 |
| `pre_checkout_query` | Decided by the precheck use case; answered with `answerPreCheckoutQuery`: `ok: true`, or `ok: false` with `error_message` = the refusal text in the user's language. Bounded: 5 s for the decision, 4 s for the answer (Telegram waits 10 s); a decision that is late or fails is a refusal. Nothing is recorded. | 200 |
| `message.successful_payment` | The account is ensured, then the grant records the charge (charge id, amount, currency, invoice payload) and registers it in Adapty. Reply: a confirmation with the expiry Adapty reported, or "activated within a few minutes" when it could not be registered at once, with the button. | 200 once the charge is recorded; 503 only if it could not be |
| `message.refunded_payment` | Telegram refunded a Stars payment: the refund is registered in Adapty and the charge marked REFUNDED (the void use case). Handled before the sender checks of the other messages: the Bot API does not document the sender of this service message, and only the charge id is needed. A refund of an unknown charge is logged at ERROR (`STARS_REFUND_NOT_APPLIED`) and final. | 200; 503 when Adapty or the lock failed (Telegram delivers it again) |
| anything else: group chats, other bots, edited messages, a body that is not an update | Ignored. | 200 |

All answers are an empty body.

**The website button.** The `/start` and `/paysupport` replies and the
traffic-suspension notices carry, after the Mini App button, a plain URL button
"Our website" (en, es, pt, ru) to the site's home page in the user's language,
`TELEGRAM_SITE_URL/<en|es|pt|ru>` (English for any other). It is in bot chat
messages only, never in the Mini App. The label is the notice
`BOT_WEBSITE_BUTTON`; the URL comes from `notices.site_url`.

**Delivered once.** Telegram delivers an update again until it gets a 2xx. Each
update id is remembered in Redis (`telegram:update:<id>`, 7 days): a repeat of a
handled update is answered 200 and does nothing; one that another request is
handling at that moment is answered 503 (Telegram tries again). Without Redis
updates are still handled; the grant is idempotent by itself, a greeting may
repeat.

**A paid charge is never lost.** The grant works in two steps
(`GrantStarsPaymentUseCase`):

1. *Record.* The charge is upserted by its `telegram_payment_charge_id`
   (`$setOnInsert`, unique index) before anything else, without any lock or
   Redis; MongoDB is all it needs. From then on the webhook answers Telegram 200.
   Only if this step fails (MongoDB unreachable) is the answer 503, so that
   Telegram delivers the payment again; the log line is
   `STARS_CHARGE_NOT_RECORDED` at ERROR.
2. *Settle.* Under the charge's lock, waited for at most 5 seconds, the charge
   is checked against the record and registered in Adapty (see "Through
   Adapty"). When that cannot happen now (Adapty fails or refuses, Redis is
   down, the account is not created yet, e.g. a race with `/start`), the charge
   stays PENDING, the user is told it will be activated within minutes, and the
   sweep settles it (below).

Charges that will never apply are stored REJECTED by the grant and answered 200
with a "payment received, not applied, support notified" message: wrong amount
or currency, invoice of another account (`payload_mismatch`), malformed
payload, product not sold, a charge re-reported with other data
(`charge_mismatch`), a refunded charge (`charge_closed`), a charge on file for
an account that is not the payer's (`other_account`). An invoice made for the
payer's own former account (deleted, same Telegram id) counts as the payer's. REJECTED is final: a person decides between a refund and a
manual grant. A payer without an account is not rejected at once (that can be a
moment's race); see the sweep.

**The sweep** (heartbeat, every tick, one pass at a time): every charge PENDING for
more than 2 minutes is settled. The sweep never creates an account (the
webhook ensures it before recording; a user may have deleted theirs since). A
payer who deleted their account is REJECTED at once (`no_account`); one who
never had an account is waited for an hour (they may still start the bot) and
then REJECTED. A charge that applies is confirmed to the user through the bot,
with the webhook's own text and the Mini App button.
A charge still PENDING after 15 minutes is alarmed once (below).

**Alerts.** Every event that needs a person is logged at ERROR with a fixed
marker: `STARS_CHARGE_REJECTED`, `STARS_CHARGE_MISMATCH`, `STARS_CHARGE_STUCK_PENDING`,
`STARS_CHARGE_NOT_RECORDED`, `STARS_REFUND_NOT_APPLIED`, `STARS_ADAPTY_REFUSED` (all but `STARS_CHARGE_NOT_RECORDED` through
`adapters/telegram/alert.py`, which also posts to the herald channel). ERROR records become
Sentry events when `SENTRY_DSN` is set (`LoggingIntegration`, event level
ERROR) and go to the log shipper when `LOGSTASH` is configured; search or alert
on the markers there. The same events are also sent to the herald Telegram
channel, but only when `TELEGRAM_HERALD_ENABLED` is true, which is **off by
default**; the herald is a convenience, not the safety net. Make sure at least
one of Sentry or Logstash is configured in production. The records themselves
are in `telegram_stars_payments` (status REJECTED, or PENDING with
`pending_alerted: true`).

- A failure in anything else (sending a message, ensuring an account on
  `/start`) is logged and the update answered 200: repeating it would only repeat it.

### Registering the bot with Telegram

Admin credential (`MANAGEMENT_USER` / `MANAGEMENT_PASSWORD`, HTTP Basic), no
scripts:

| Method | Path | What it does |
| --- | --- | --- |
| POST | `/v1/admin/telegram/bot` | Body `{"drop_pending_updates": false, "force_drop": false}` (optional). With `drop_pending_updates` and updates queued at Telegram, it refuses (409) unless `force_drop` is true: queued updates can be paid charges (`successful_payment`), and dropping them loses those payments. `setWebhook` with this environment's webhook URL, `TELEGRAM_WEBHOOK_SECRET` as the secret token and `allowed_updates: ["message", "pre_checkout_query", "subscription", "callback_query"]`; then `setMyCommands` (start, plans, terms, support, paysupport; English by default, and Russian, Spanish and Portuguese for those users) and `setChatMenuButton` so the bot's menu button opens `TELEGRAM_MINI_APP_URL` (skipped when that is empty). Answers with the status below. |
| GET | `/v1/admin/telegram/bot` | `getWebhookInfo`, next to the URL this environment expects. |

The webhook URL is `TELEGRAM_WEBHOOK_URL`, else the environment's public API
host (`SUBSCRIPTION_BASE_URL` and its fallbacks) + `/v1/telegram/webhook`; it must
be https. Setup refuses (503, nothing sent) when the secret is missing or not
32-256 characters of `A-Z a-z 0-9 _ -`; the webhook also refuses every request
while the configured secret is shorter than 32. A refusal by Telegram is 502. Run it once
per environment, and again after the URL, the secret, the Mini App URL, the allowed updates or the
command menu change.

**At start-up** every web process checks the registration once, in the
background (`ensure_bot_registered`, through the same `sync_bot` as the admin
call, which sets everything wherever the webhook points):

- `setWebhook` (URL, secret, allowed updates; never `drop_pending_updates`) is
  sent every time, so a secret rotated in Vault takes effect with a restart
  (Telegram never reports the secret back). But only when the current webhook is
  unset or already on one of this environment's hosts (`TELEGRAM_WEBHOOK_URL`,
  `SUBSCRIPTION_BASE_URL`): a webhook that points elsewhere belongs to another
  environment and is left alone, with nothing else touched, logged at ERROR
  (`TELEGRAM_BOT_OTHER_ENVIRONMENT`); the admin call repoints it.
- The command menu, the description (the text of an empty chat) and short
  description (the profile's "About") in each language, the bot's name
  (`PRODUCT_NAME`, the default name only) and the menu button are read and
  set only where they differ, one item at a time (a refusal, a 429 say, is logged
  and the rest still set). The admin call sets them all, but the name only where
  it differs (Telegram limits how often a name may change).
- With `TELEGRAM_CUSTOMER_BOT_USERNAME` set, the token must be that bot
  (`getMe`); another bot is left alone, logged at ERROR (`TELEGRAM_BOT_OTHER_BOT`).
- Nothing is done without a bot token, without a usable secret, or when this
  environment's webhook URL is not on a host it declares. What changed is logged.

## Login with Telegram

`POST /v1/auth/login/telegram` validates the Mini App's `initData` with
Telegram's documented HMAC scheme (`src/sdk/security/telegram.py`) against
`TELEGRAM_CUSTOMER_BOT_TOKEN`, finds or creates the account and returns the
normal token pair (same tokens and scopes as every other login). Data whose
`auth_date` is older than `TELEGRAM_INIT_DATA_MAX_AGE` seconds, or in the
future, is refused. A refusal is always `403 Invalid Telegram init data`; the
reason is logged, not returned. Rate limited like the other login endpoints
(`RATE_LIMIT_AUTH_*`, when `RATE_LIMIT_ENABLED`).

## Selling for Telegram Stars

### Catalogue

Telegram Stars is a store in the product catalogue (`Store.TELEGRAM_STARS`,
`duality_config.catalog`, the catalogue duality-config builds). A duality-config product that has
`stores.telegramStars.priceStars` and a one-month period is sold there as a
**Telegram Stars subscription**: `createInvoiceLink` with
`subscription_period=2592000`, the only period Telegram allows ("Currently, it
must always be 2592000 (30 days)"), renewed by Telegram every 30 days. Which
products those are, and their prices in Stars, is the catalogue's (in the package's
example catalogue: `basic_monthly`). The Mini App and the invoice name the product by
its config id; Adapty knows it by the product's custom store product id
(`stores.customStore`).

**The pin.** `pyproject.toml` pins duality-config by tag. Until the pin reaches a
release that carries the Stars prices, the catalogue sells nothing for Stars:
`GET /v1/telegram/stars/products` is an empty list and a reported payment is
recorded as REJECTED (`unknown_product`). Nothing else has to change in this
repo when the pin is bumped.

### Endpoints of the Mini App

Access token from the Telegram login.

| Method | Path | Scope | Purpose |
| --- | --- | --- | --- |
| GET | `/v1/telegram/stars/products` | `profile.read` | Price list. |
| POST | `/v1/telegram/stars/invoice` | `profile.write` | Invoice link for `Telegram.WebApp.openInvoice`. |
| GET | `/v1/profile/subscription` | `profile.read` | Plan, expiry, usage, subscription URL. |
| POST | `/v1/profile/subscription/rotate` | `profile.write` | New subscription URL. |

Precheck and grant are not endpoints: the webhook calls them. Request and
response models: `src/usecases/api/subscription/telegram_stars/models.py`.

### Invoice payload

Telegram hands the payload of an invoice back unchanged in the pre-checkout
query, in every payment of a subscription and in its `subscription` updates. It
names the product, the account the invoice was made for, and the subscription
(`telegram_stars/payload.py`):

```
dv2:<product_id>:<user_id as 32 lowercase hex digits>:<subscription nonce, 16 hex digits>

dv2:basic_monthly:0b0e7a5c9d3f4c1e8a2b6d7e9f001122:5f2c0e9a1b3d4c6e
```

- `product_id` is the id from the price list (`[a-z0-9_]{1,48}`).
- `user_id` is the Duality account (`user_id` of the login response), not the
  Telegram id.
- The nonce is new for every invoice link, so one payload is one subscription:
  its renewals and its cancellation are matched to it, also for a user who
  subscribed before.
- At most 128 bytes (Telegram's limit); a dv2 payload is at most 102.
- `dv1:<product_id>:<user_id>` (no nonce), on invoices made before, is still read.

**Every invoice carries this payload.** The backend creates the invoices
(`POST /v1/telegram/stars/invoice`); should anything else ever create one for
this bot, it must use the same format. The webhook passes `invoice_payload`
from the pre-checkout query and from the successful payment to precheck and to
the grant unchanged. Both refuse a payload that is not in this format
(`invalid_payload`) and one made for another account than the payer's
(`payload_mismatch`): an invoice link is tied to its account and cannot be paid
by someone else for themselves. The payload is stored with the charge.

### The flow

The Mini App calls `POST /v1/telegram/stars/invoice` with a `product_id` from
the price list. When the answer is `ok`, it calls
`Telegram.WebApp.openInvoice(invoice_link)`; when not, it shows `message`.
Telegram then sends the bot a `pre_checkout_query`, which the webhook answers
from precheck, and after the payment a `successful_payment` message, which the
webhook grants and confirms to the user in the chat. The Mini App learns the
result by reading `GET /v1/profile/subscription` again.

**Invoice link.** The endpoint runs the checks of precheck before anything is
shown to the user (the account has a Telegram identity, is not banned, accepted
the policies, has no active subscription or LIFETIME; the product is sold for
Stars), then calls the Bot API `createInvoiceLink` with the customer bot token:
currency `XTR`, empty provider token, one price equal to the catalogue Stars
price, title and description in the user's language
(`telegram_messages.py`, `INVOICE_TITLE` / `INVOICE_DESCRIPTION`). A refusal is
`200` with `ok: false` and the `reason` / `message` of precheck. A Bot API
failure is `502 Telegram is unavailable, try again`, with nothing of the request
in the response or the logs; without a configured bot token it is `503`.

**The bot token and logs.** A Bot API URL contains the token, and httpx logs
every request URL at INFO on its `httpx` logger (WARNING in production, DEBUG
while `Settings.DEBUG` is on). `telegram_log_redaction.py` removes the token from
those records, and the client raises errors that carry only the kind of failure.

**Grant.** Idempotent on `telegram_payment_charge_id`: a charge is recorded
once and registered in Adapty once (`already_processed` tells a repeat). The
record made by the first report is the truth about the charge: a later report of
the same charge id must carry the same amount, currency, product and payer,
otherwise it is refused (`charge_mismatch`), nothing is changed and it is
alerted. A charge is always stored, because the money was already taken, also
when the payer has no account (`user_id: null`). One that cannot be granted is
stored REJECTED with its reason and alerted (`STARS_CHARGE_REJECTED`), and the
grant answers 409; REJECTED is final.

**Refunds and taking a purchase back.** `POST /v1/admin/telegram/stars/payments/{charge_id}/void`
(admin credential), body `{"refunded": true}` (REFUNDED, default) or `false`
(VOID); Telegram's own refunds arrive as `message.refunded_payment` and take the
same path. A charge registered in Adapty has its refund registered there (below);
one never registered is only marked, and the sweep leaves it. A closed charge
reported again is refused (`charge_closed`). The endpoint does not call Telegram:
the refund itself (`refundStarPayment`) is made separately.

### Through Adapty

Every Stars payment is one period of a subscription in Adapty: the backend
records it and registers it, and Adapty's subscription events write the tier.

1. The charge is recorded (idempotent on `telegram_payment_charge_id`).
2. `register_external_purchase` (`usecases/api/subscription/adapty_purchase.py`,
   shared with vouchers and payment methods) ensures the account's Adapty profile
   (`create_profile`, idempotent, best-effort: a failure there does not stop the
   purchase), then calls `setTransaction`:
   `store=telegram_stars` (the custom store in the Adapty dashboard),
   `purchase_type=subscription`, `store_product_id` = the product's custom store id,
   `store_transaction_id` = the charge id (hashed when longer than Adapty's 50
   characters), `store_original_transaction_id` = the first charge of the
   subscription (the same across renewals), `originally_purchased_at` = when that
   first charge was paid, `purchased_at` = this payment, `expires_at` =
   Telegram's `subscription_expiration_date` (one period after the payment for a
   payment without it), `renew_status` = whether it is a Telegram subscription
   payment (`is_recurring`), `customer_user_id` = the account id, and
   `priceUSD` from duality-config in USD (Adapty needs an ISO currency; XTR is
   not one). A renewal is a `successful_payment` with `is_recurring` and without
   `is_first_recurring`: a new transaction id under the same original one, which
   Adapty reports as `subscription_renewed`. Renewals have no pre-checkout
   query, so nothing refuses them.
3. Adapty sends `subscription_started` / `subscription_renewed` (and
   `access_level_updated`); the adapty_v2 processors write SUBSCRIPTION until
   the period's end with unlimited traffic, unless the account holds an active
   subscription that must not be overwritten: of the same level, one that runs at
   least as long; of another level, one that ranks higher (Premium over Basic).
   A higher level bought on top of a lower one is applied. `subscription_expired`,
   `subscription_refunded`, an inactive access level and the refund of a
   one-time purchase from these stores end the tier only while it is still this
   purchase's: SUBSCRIPTION of the purchase's level, ending within an hour of the
   end we registered (`tier_is_this_purchase`). The purchase is found by the
   event's `transaction_id` in our records (a charge's or a payment method's
   payment's `adapty_transaction_id`), so the event's own dates do not matter
   (Adapty's refund events carry the refund time); only without a record are
   they used. A tier another store wrote since is left alone.
   `non_subscription_purchase` from these stores (charges registered as one-time
   purchases before subscriptions) is acknowledged without a data package.

**Renewal changes.** Telegram tells the bot when the user cancels the renewal,
re-enables it, or a renewal payment fails: `Update.subscription`
(`BotSubscriptionUpdated`, `state` "canceled" / "active" / "failed"; the webhook
asks for `subscription` updates). The current period's transaction is sent again
(the same `store_transaction_id`: an update, not a renewal) with the new
`renew_status`, `renew_status_changed_at`, and `billing_issue_detected_at` for a
failed payment; the charge keeps `renews`. Without a renewal the subscription
expires at the period's end (`subscription_expired`).

**The renewal boundary.** A renewing period is sent with
`grace_period_expires_at` = `expires_at` + 24 h (`RENEWAL_GRACE`), and the tier
of a renewing custom-store period is written until its end plus that grace. At
the end of a period Telegram charges the next one and the webhook registers it
within seconds; `subscription_renewed` then moves the tier's end to the new
period (+ grace). So the tier never lapses between periods. If no renewal is
paid, Adapty expires the subscription and the tier, written by that purchase
(matched with or without the grace), ends; at the latest it reads as free when
the grace runs out. A period whose renewal is off (cancelled) has no grace and
ends on time; a tier written with the grace before a cancellation keeps it.

**Stopping the renewal from our side** (`telegram_stars/renewal.py:stop_renewal`):
when the account is deleted, when a subscription period is refunded or voided,
and when a renewal is rejected because its payer has no account, the bot calls
`editUserStarSubscription(user, charge, is_canceled=true)` so Telegram charges no
further period (with the subscription's first charge id, and the latest one if
Telegram refuses it; the accepted one is logged), the current period is sent to Adapty with
`renew_status` false, and the charge keeps `renews` false. Best-effort: a step
that fails is alerted (`STARS_RENEWAL_NOT_STOPPED`) for a person to finish.

The payer is told the expiry only when Adapty's answer has the access level
active; otherwise "payment received, activating". A 4xx from Adapty (product or
store not set up there) is not retried: the charge stays PENDING with
`adapty_refused`, is alerted once (`STARS_ADAPTY_REFUSED`), the payer is told
support is checking it, and the sweep leaves it (a 4xx right after the profile
could not be ensured counts as passing and is retried).

Adapty treats the same `store_transaction_id` as the same transaction, so a
repeat updates rather than adds. A refund (of any period, a renewal included)
sends that period's transaction again with `refunded_at` and
`cancellation_reason=refund`, on the terms it was registered with (a charge
registered as a one-time purchase is refunded as one). A refund or void of any
period also cancels the subscription's renewal (see "Stopping the renewal from
our side"). Precheck refuses
LIFETIME and an active subscription: one from another store ("already active in
the app", `already_subscribed`), or the account's own Stars subscription, which
renews by itself (`stars_subscribed`). A Stars subscription cancelled in
Telegram may be bought again in its last 3 days (`RENEW_WINDOW`, accepting the
overlap); before that the user is told when it ends (`stars_cancelled`).

**Plan in `GET /v1/profile/subscription`.** `plan.source` is `telegram_stars`
when the tier is the period of one of the account's Stars charges (same level,
same end), `store` for any other paid tier, `free` otherwise. `plan.will_renew`
is true for a Stars subscription whose renewal is on (not cancelled in
Telegram). `telegram_paid_until` is removed. Nothing in the backend acts on the expiry: an expired SUBSCRIPTION reads as
free (`tier.is_premium`), as for every store.

## Payment methods outside Stars

The catalogue's payment methods besides the stores, Stripe and Stars, their providers, the checkout
and the providers' callbacks are described in [`PAYMENT_METHODS.md`](PAYMENT_METHODS.md). The bot's
`/plans` shows them: for a method a provider takes, the pay button opens the provider's payment page.

## Messages to the user

`SendTelegramEvent` (`src/tasks/notifications/send_telegram.py`) is a notification
channel next to email and push: a message is queued in arq and sent by the task
worker through the customer bot (`TelegramNotificationsAdapter`, Bot API
`sendMessage`). Up to 4 attempts; a user who blocked the bot is not retried.
Nothing is queued while `TELEGRAM_CUSTOMER_BOT_TOKEN` is empty.

- **Traffic suspension.** When the existing traffic-limit suspension
  (`UserTrafficInterface.suspend`) fires for an account with a `telegram_id`, the
  user is told, with the day traffic is given back when there is one, written in
  the user's language without the time ("17 October", "17 de octubre", "17 de
  outubro", "17 октября"; the day is taken in UTC), with the Mini App button and
  the website button. The call cannot raise into the suspension.
- **Payment registered by the sweep.** The webhook's own confirmation, sent
  when a charge the webhook could not register is registered later.

Texts are in the Mini App's languages, English, Spanish, Portuguese and Russian
(`src/adapters/notifications/telegram_messages.py`), chosen by the account's
`language_code`; any other language gets English. They follow one style: plain
and factual, short sentences, second person, no exclamation marks, emoji or
em-dashes (a test checks). Chat messages are sent with `parse_mode` HTML: a bold
heading where a message lists links or steps, links named after their
destination; placeholder values are escaped. Only the chat messages listed in
`HTML_NOTICES` carry markup; pre-checkout answers, the Mini App's refusal texts,
the invoice, buttons, commands and the bot's profile are plain. user-api has no localisation layer
(emails and pushes are English only), so the strings live next to the adapter.

## Subscription URL

The user imports one URL into a third-party VPN client (Happ, v2RayTun,
Shadowrocket, Karing, ...). The fleet serves Trojan over WebSocket + TLS only,
and so does the subscription.

| Method | Path | Auth | Purpose |
| --- | --- | --- | --- |
| GET | `/v1/sub/{token}` | none: the token is the credential | What the client fetches and refreshes. |
| GET | `/v1/profile/subscription` | access token (`profile.read`) | Mini App: plan, expiry, usage, the URL. |
| POST | `/v1/profile/subscription/rotate` | access token (`profile.write`) | New URL; revokes the credentials handed out so far. |

**Token.** `users.subscription_token`: 256 random bits, created the first time
the URL is asked for. It is the only thing between the internet and the
account's VPN credentials, so it is kept out of the application access log
(`/v1/sub/***`) and out of Redis keys (the rate-limit counter uses a digest). A
malformed token is refused without a database lookup; an unknown one is a bare
404. **Rotation** stores a new token (the old URL stops resolving at once) and
revokes all of the account's credentials on the nodes, because a link already
copied out of the old URL holds the credentials themselves. The Duality apps of
the same account get new credentials at their next connect. The response says
how many credentials a node did not confirm removing; rotate again in that case.

**Formats** (`src/usecases/api/vpn/subscription/format.py`)

- *links* (default): a base64 list of `trojan://` links, one per server the
  account's tier allows, built by the existing
  `SubscribeDualityNodesListUseCase.create_subscription_url`. Every client takes
  it. It carries servers only: no routing rules and no bridge chain.
- *xray JSON*: a JSON array of complete xray-core configs, one per region, each
  with a `remarks` name. Each is the config `POST /v3/vpn/config` builds
  (`create_xray_config_multi_region`, torrent block, direct-domain rules) with
  what a standalone client needs added around it (`remarks`, loopback socks/http
  inbounds on 10808/10809, DNS). This is the "v2ray-json" / "xray-json"
  subscription format Xray-core clients read. Served when the client asks
  with `?format=json`, or when its User-Agent is one of the Xray-core clients
  known to read it (`XRAY_JSON_CLIENTS`, `subscription/format.py`): `Happ/` from
  1.63.1, `v2rayNG/` from 1.8.29, `v2rayN/` from 6.40, `Streisand`. Everything
  else gets links. `?format=links` forces links. `subscription_url_xray_json` in
  the info endpoints is the URL with `?format=json`, for an Xray-core client the
  rules do not know (v2RayTun's User-Agent has not been verified).

**The bridge chain** (xray JSON only). The config chains through the bridges
under the same rule as for the apps (`docs/ROUTING.md`, "Bridges"). The account
keeps the bridge chain for 30 days after it was last given it (Redis
`subscription:bridged:<user>`), and `?bridge=1` / `?bridge=0` force it either
way. Plain links cannot express a chain.

**Headers.** `subscription-userinfo: upload=0; download=<used>; total=<limit, 0 = unlimited>; expire=<unix time the plan ends, 0 = none>`,
`profile-title` (`base64:` form), `profile-update-interval` (hours),
`support-url` when configured, `cache-control: no-store`.

**Who gets servers.** The checks of `POST /v3/vpn/config`: an active account,
not banned, policies accepted, not suspended by the traffic limit. Otherwise the
answer is a valid subscription with no servers (an empty list / `[]`) and the
same headers, never an error, so the client refreshes cleanly and shows the
usage. An account whose plan ended is a free account: it gets the free servers.
The default data package is set at the first fetch, as the config endpoint does.

**Load.** Credentials the account already has (the apps issue them when the
user connects) are read in one query and all served. A subscription itself
issues sparingly, because each credential is a request to a VPN node under the
lock an app connect on that node also needs (`issueAccessServer`), and stays on
the node:

- one server per region, not every server the tier allows (chosen stably per
  account and spread across accounts), plus one bridge when the config is
  bridged. An account that only uses the subscription holds one credential per
  region; a free account is not left with a credential on every free node;
- at most `SUBSCRIPTION_MAX_ISSUE_PER_REQUEST` per fetch, waited for at most
  `SUBSCRIPTION_ISSUE_TIMEOUT` seconds; regions left over get theirs at a later
  refresh. Nothing is issued in the background;
- at most `SUBSCRIPTION_MAX_CONCURRENT_ISSUES` at any moment across all web
  processes (a counter in Redis). A burst of new subscriptions gets partial
  subscriptions that fill in over the next refreshes instead of occupying the
  nodes; when Redis cannot count, nothing is issued;
- on demand only, never from the access pool, which stays for app connects;
- `issue_access` (shared with the apps) looks for an existing access again
  under the node's lock, so two requests of one user never create two
  credentials on one node.

An issue that outlives the wait is not cancelled (a credential half-created on a
node would be orphaned). A second request of the same account while one is
issuing serves what exists.

**Limits.** Two, both always on: they do not depend on `RATE_LIMIT_ENABLED`
(off by default), because this endpoint hands out credentials for a token in the
URL. Per client address (`RATE_LIMIT_SUBSCRIPTION_REQUESTS` per
`_WINDOW`), which slows guessing of tokens; keyed by `X-Real-IP`, the address
nginx establishes (`config/nginx.conf`: realip module), not by the first
`X-Forwarded-For` value, which nginx only appends to and which is therefore
whatever the client sent. Per subscription (`RATE_LIMIT_SUBSCRIPTION_TOKEN_*`),
counted only after the token was found to belong to an account, so made-up
tokens cannot fill a counter. Over the limit: a bare 429 with `Retry-After`. If
Redis cannot count, requests are let through. The counter is one atomic script
(count, and set the expiry when there is none), so a counter can never be left
without an expiry and lock a client out.

The other limiters of the service (login, admin) still key by the first
`X-Forwarded-For` value, which a client can set freely behind this nginx
configuration; that is existing behaviour and was not changed here.

**Who can have a subscription URL.** Any account: `GET /v1/profile/subscription`
is an ordinary authenticated endpoint, so every existing app user, store
subscribers included, can obtain a subscription URL and use the service from a
third-party client with the entitlement they already have. This is intended; it
is not limited to accounts that came through Telegram.

## Secrets in URLs and headers

Two URLs of this service carry a secret in their path: the Bot API URL
(`/bot<token>/...`) and, with the subscription URL, `/v1/sub/<token>`.

- **Logs.** httpx logs every request URL at INFO on its `httpx` logger (WARNING
  in production, DEBUG while `Settings.DEBUG` is on).
  `sdk/security/telegram_log_redaction.py` removes the bot token from
  those records.
- **Sentry.** The SDK records the request URL on events and transactions, and
  its httpx integration records outgoing URLs as span descriptions and
  breadcrumbs. `application/setup/sentry_scrub.py` rewrites both patterns in
  `before_send`, `before_send_transaction` and `before_breadcrumb`.
- **The webhook secret.** Telegram sends it as the
  `X-Telegram-Bot-Api-Secret-Token` header, which Sentry records with an event
  raised in that request (its denylist matches whole key names like `token`,
  not this header). The same scrubber masks that header under any spelling,
  also as a `[name, value]` pair, and masks the configured secret wherever it
  appears as a value.

## Settings (Vault: `services/data/<environment>/user-api`)

| Key | Default | Meaning |
| --- | --- | --- |
| `TELEGRAM_CUSTOMER_BOT_TOKEN` | `""` | **Required.** Bot API token of the customer bot: initData validation and every Bot API call. Empty: login answers 503, invoices 503, the bot sends nothing. |
| `TELEGRAM_WEBHOOK_SECRET` | `""` | **Required.** Secret Telegram sends with every update (`X-Telegram-Bot-Api-Secret-Token`); 32-256 characters of `A-Z a-z 0-9 _ -`, e.g. `openssl rand -hex 32`. Empty: the webhook answers 401 to everything and setup refuses. |
| `TELEGRAM_MINI_APP_URL` | `""` | **Required.** https URL of the Mini App (the website). What the bot's button and menu button open. Empty: messages have no button, the menu button is not set. |
| `TELEGRAM_WEBHOOK_URL` | `""` | Full webhook URL, when it is not the public API host + `/v1/telegram/webhook`. |
| `TELEGRAM_CUSTOMER_BOT_USERNAME` | `""` | The bot's @username, optional: when set, the start-up registration touches nothing if the token is another bot. |
| `PRODUCT_NAME` | `Duality VPN` | Display name: the bot's name and menu button, and the name clients show for the subscription. |
| `TELEGRAM_SUPPORT_EMAIL` | `support@example.com` | Address the bot's `/support` and `/paysupport` give. |
| `TELEGRAM_SITE_URL` | `https://example.com` | Site the bot's `/terms` and website buttons link to, and the host of partner share links and tracked links (`/r/<code>[/<slug>]`, docs/PARTNERS.md). Production: a dedicated host such as `https://links.example.com`, a mirror proxied to the main site; not a locale mirror such as `ru.example.com`. |
| `TELEGRAM_INIT_DATA_MAX_AGE` | `3600` | Maximum age of `initData`, seconds. |
| `SUBSCRIPTION_BASE_URL` | `""` | **Required.** Scheme and host of the subscription URL (and of the default webhook URL), e.g. `https://t.example.com`. Empty: `https://` + `CONFIRMATION_BASE_URL`, else `APP_DOMAIN`. Set it per environment. |
| `SUBSCRIPTION_UPDATE_INTERVAL_HOURS` | `2` | How often clients are asked to refresh. |
| `SUBSCRIPTION_SUPPORT_URL` | `""` | Support link shown by clients; omitted when empty. |
| `SUBSCRIPTION_MAX_ISSUE_PER_REQUEST` | `6` | Credentials issued while a subscription request waits. |
| `SUBSCRIPTION_ISSUE_TIMEOUT` | `8` | Seconds a subscription request waits for them. |
| `SUBSCRIPTION_MAX_CONCURRENT_ISSUES` | `4` | Credentials being issued for subscriptions at once, service-wide. |
| `RATE_LIMIT_SUBSCRIPTION_REQUESTS` / `_WINDOW` | `30` / `60` | Subscription fetches per client IP. |
| `RATE_LIMIT_SUBSCRIPTION_TOKEN_REQUESTS` / `_WINDOW` | `12` / `60` | Fetches of one subscription. |

The web, task worker and heartbeat containers all read the same Vault path. The
bot token is used by the web process (login, invoices, the webhook's replies)
and by the task worker (suspension messages, confirmations from the sweep). The
grant and refunds use `ADAPTY_SECRET_KEY`, as vouchers and payment methods do. After the settings
are in place and the containers restarted, register the bot once:
`POST /v1/admin/telegram/bot`.

Settings are read at process start: a change needs a restart of the containers.

## MongoDB

Indexes are declared in `src/application/setup/indexes.py` and created by the web
application at start-up (`ensure_indexes`, in the background). Deploys have no
migration step, and start-up is what runs on every deploy; creating an index
that exists is a no-op, so every replica does it on every start. An index that
cannot be built (a unique one over existing duplicates) is logged as an error
and reported to the herald channel; the application starts without it.

| Collection | Index | Why |
| --- | --- | --- |
| `users` | `telegram_id_unique`: `{telegram_id: 1}`, unique, partial `{telegram_id: {$gt: 0}, is_active: true}` | One active account per Telegram user; the lookup of every Telegram login. Partial, not sparse: every document stores the field (`null` without a Telegram identity), and a deactivated account keeps its id. |
| `telegram_stars_payments` | `charge_id_unique`: `{telegram_payment_charge_id: 1}`, unique | One record per Telegram charge: the backstop of the grant's idempotency. |
| `telegram_stars_payments` | `user_status`: `{user_id: 1, status: 1}` | A user's applied charges (precheck: is the subscription a Stars one). |
| `telegram_stars_payments` | `subscription`: `{telegram_id: 1, invoice_payload: 1}` | The charges of one Stars subscription: renewals, cancellation. |
| `adapty_processed_events` | `webhook_unique`: `{event_id: 1, user_id: 1, event_type: 1}`, unique | Adapty webhook deduplication: one record per webhook, several types share one `profile_event_id`. The earlier unique `{event_id: 1, user_id: 1}`, if it exists, is dropped at start-up (`OBSOLETE_INDEXES`). |
| `telegram_stars_payments` | `status_created`: `{status: 1, created_ts: 1}` | The sweep of charges that stayed PENDING. |

The indexes `users.telegram_plan_active_until`, `users.carry_plan_from` and
`telegram_stars_payments.status_active_until` of the earlier
Telegram plan are no longer declared; where they were created they can be
dropped by hand.

Uniqueness is also kept in code by a per Telegram user lock around
find-or-create (`telegramAccount:<id>`).

The subscription URL adds `users.subscription_token_unique`
(`{subscription_token: 1}`, unique, partial `{subscription_token: {$gt: ""}}`):
every fetch of a subscription looks the account up by it. Created at start-up
like the others (`application/setup/indexes.py`).

**No migration.** Old fields
(`telegram_plan`, `carry_plan_from`, a charge's `active_until`, ...) are ignored. 
