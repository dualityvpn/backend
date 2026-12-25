# Partner sales

A partner (a blogger or creator) is a promo campaign whose id starts with the catalogue's
`campaignPrefix` (`creator_<name>`). Its promo codes are made with `POST /v1/admin/promo-code`
under that `campaign_id`. An account that entered one of its codes shortly before its first paid
purchase is the partner's for good. Every payment of that account is the partner's sale, and the
partner gets a share of it once the money has arrived. The code is in this repository:
`src/model/partner/`, `src/usecases/api/partner/`, `src/usecases/api/admin/partners/` and
`src/usecases/api/subscription/adapty_v2/partner_sale.py`; the partner (site cabinet and customer bot) in
`src/model/partner/partner.py`, `src/model/partner/payout.py`, `src/model/partner/code.py` (self-signup codes),
`src/model/partner/review.py` (payout flags), `src/usecases/api/partner/signup.py`, the cabinet's
endpoints in `src/application/web/endpoints/partner.py` and the bot's commands in
`src/usecases/api/telegram_bot/partner.py`.

## Terms

The terms are the `partners` block of the catalogue's `plans.json`, read through duality-config's
`InstalledConfig.partners()` (from 7.0.0). A process does not start without the block
(`require_catalog`).

| Field | What it decides |
|---|---|
| `attributionWindowDays` | An account is a partner's when it entered the partner's code at most this many days before its first paid purchase |
| `campaignPrefix` | Promo campaigns whose id starts with it are partners; other campaigns are not counted |
| `fullSharePayments` | How many first payments of an account (per campaign) are shared at `fullSharePercent` |
| `fullSharePercent` | Percent of each of those payments' net revenue owed to the partner |
| `laterSharePercent` | Percent of each later payment's net revenue (renewals and new purchases) |
| `minimumPayoutUsd` | A payable share below this is not due yet |
| `payoutDelayDays` | A payment's share is payable this many days after the end of the month (UTC) the payment was in |
| `payoutWithinDays` | A payout request is paid within this many days; the bot tells the partner, `/payouts` flags older requests |
| `codeBonusPackage` | The `internalPackageId` of the one-time package an account gets for entering the code of a partner who signed up by himself, when it gets no premium trial (from duality-config 8.0.0) |
| `followerPremiumTrial` | Optional: `productId`, `days`, `reportedPrice`, `reportedCurrency` of the subscription period a partner's code gives free, once per account (see "The follower's premium trial"; from duality-config 8.2.0) |

## Recording

Every purchase of every store reaches the backend as an Adapty webhook
(`ProcessAdaptyEventV2UseCase`). Once the webhook has been processed, `_record_partner_sale`
passes the payment and refund webhooks to `RecordPartnerSaleUseCase`:

| Adapty event | Is |
|---|---|
| `subscription_started`, `trial_converted`, `non_subscription_purchase` | A purchase |
| `subscription_renewed` | A renewal |
| `subscription_refunded`, `non_subscription_purchase_refunded` | A refund |
| any other | Nothing |

- **Not counted.** Events whose `environment` is not `Production`, and the `voucher` store, whose
  price is the catalogue's nominal `voucher.reportedPrice` (or a premium trial's
  `followerPremiumTrial.reportedPrice`). These events decide nothing either.
- **Attribution, once per account.** The account's first counted payment decides the attribution,
  and the decision is stored in `partner_accounts`.
  - If that payment is a purchase, the account goes to the code entry (`referral_records`,
    `code_type` `promo_code`, campaign with the prefix) made last at or before it and at most
    `attributionWindowDays` before it. If there is no such entry, the account is no partner's.
  - The entry counts only when the purchase is the account's first paid purchase ever. Its Adapty
    profile (`GET /profile/`, read after Adapty has recorded the purchase) must have a
    `total_revenue_usd` of no more than this purchase's `price_usd`, plus the catalogue's nominal
    `voucher.reportedPrice` for each voucher key the account redeemed and `followerPremiumTrial.reportedPrice`
    when it was given the premium trial (`unpaid_revenue_usd`), plus half a cent. This
    holds whether Adapty's total is gross or net. A total above that means the account paid
    before (for example, an earlier subscription that lapsed), and it is no partner's. The profile is read only for an account with a partner's entry
    in the window. Without a profile nothing is decided, and the failure is alerted.
  - The entry does not count when the account is the partner's own: it is the partner's account
    (`partners.user_id`), or its Telegram login (`users.telegram_id`) is the partner's Telegram id
    (see "Self-dealing").
  - If that payment is a renewal, the account paid before partners were counted, so it is no
    partner's.
  - The decision never changes. Codes entered later do not move the account, and the window does
    not apply to its later payments.
- **Sales.** Every payment of a partner's account is a `sale` with a `payment_number`: the
  account's numbered sales in the campaign so far, plus one. The partner's `share_percent` is
  `fullSharePercent` up to `fullSharePayments`, then `laterSharePercent`. `share_usd` is that
  percent of `net_revenue_usd`, rounded to the cent.
- **No revenue.** A payment whose `net_revenue_usd` is 0 is recorded with no `payment_number`, a
  `share_percent` of 0 and a `share_usd` of 0, so the next payment with revenue takes the number.
  Google Play can report a purchase with zero amounts; it then reports the paid transaction under
  another transaction id, which arrives as a payment of its own.
- **Amounts.** Each sale stores the event's `price_usd`, `proceeds_usd` (after the store's cut)
  and `net_revenue_usd` (after the cut and taxes), as Adapty sends them. A partner's payment
  without them is not recorded and raises an alert.
- **Refund.** A refund of a transaction with a recorded sale records a `refund` entry: a copy of
  the sale (campaign, payment number, share percent) with its amounts and `share_usd` negative,
  dated at the refund. A refunded payment keeps its number. A refund of a transaction without a
  sale records nothing.
- **Once.** Each store transaction id has at most one `sale` and one `refund`. Entries are written
  with `$setOnInsert` under the unique index `partner_sales.transaction_kind_unique`, so a retried
  or repeated webhook records nothing more. `account_payment_unique` keeps two payments arriving at
  once from taking the same number. The one that loses fails and is alerted, to be replayed.
- **Failure.** Recording never fails the webhook. A failure is logged and sent to the herald as
  `PARTNER_SALE_NOT_RECORDED`, with the event type and id.

| Collection | One document per | Fields |
|---|---|---|
| `partner_accounts` | paying account | `user_id`, `campaign_id` (None: no partner), `referral_record_id`, `first_paid_at`, `first_transaction_id`, `decided_at` |
| `partner_sales` | store transaction and kind | `uuid`, `campaign_id`, `user_id`, `kind` (`sale` / `refund`), `event_id`, `event_type`, `store`, `vendor_product_id`, `transaction_id`, `original_transaction_id`, `revenue` (`price_usd`, `proceeds_usd`, `net_revenue_usd`), `payment_number`, `share_percent`, `share_usd`, `occurred_at`, `occurred_ts`, `referral_record_id`, `recorded_at` |

Indexes:

- `partner_accounts.user_id_unique`
- `partner_sales.transaction_kind_unique`
- `partner_sales.account_payment_unique` (entries with a number)
- `partner_sales.occurred_ts`, for report periods
- `referral_records.referred_code_type`, for an account's entries

## Report

The report is served two ways:

- `GET /v1/admin/partners/stats?start=YYYY-MM-DD&end=YYYY-MM-DD`, with basic auth
  (`MANAGEMENT_USER` / `MANAGEMENT_PASSWORD`) and `admin_rate_limiter`
- the operator bot's `/partner_stats [YYYY-MM]`, for `TELEGRAM_SUPER_USERS`

The period is `[start, end)` in UTC days, or a calendar month. With no period given, it is the
last full month.

The report has one row for each partner campaign with a code entry or a `partner_sales` entry in
the period:

| Field | What it counts |
|---|---|
| `accounts_entered` | Accounts that entered a code of the campaign in the period |
| `paying_accounts` | Accounts with a numbered payment in the period |
| `sales`, `refunds` | Numbered payments, and refunds of them, in the period |
| `net_revenue_usd` | Net revenue of the sales less the refunds |
| `share_usd` | The partner's share of the sales less the refunds |
| `payable_usd` | The share of the entries whose month ended at least `payoutDelayDays` ago: those before `payable_before`, the start of the month `payoutDelayDays` before now |
| `payout_due` | `payable_usd` reaches `minimumPayoutUsd` |
| `payout_wallet` | The wallet the partner set (see "The partner cabinet"); none: `no wallet` in the bot |

The report holds campaign ids, counts, amounts and payout wallets, with no account id, e-mail or
name. `payable_usd` and `payout_due` count the period only; what a partner can be paid is the
balance below, over all time.

## The partner cabinet

A partner is an **account** (`partners.user_id`): whoever signs in to it, by e-mail on the site, in
the apps or with Telegram, is the partner. The partner's home is the cabinet of the site
(`/partner`): he becomes a partner there with one click and sees his code,
share link, customers, earnings, balance, wallet and payouts. The customer bot is a second way in
to the same use cases (see "In the customer bot"); nothing is only in the bot. A partner is paid in
USDC on Polygon (PoS), to an EVM address (`0x...`). Payouts were in USDT on Tron (TRC-20) before; see
"Wallets set before USDC" for the TRC-20 addresses still stored.

### Endpoints

With a user token (`Authorization: Bearer`, scope `profile_read`), `src/application/web/endpoints/partner.py`:

| Route | Use case | Answer | Refusals |
|---|---|---|---|
| `GET /v1/partner` | `PartnerOverviewUseCase` | The overview (below) | 404 `16004`: the account is no partner |
| `POST /v1/partner/signup` `{"language_code": "en", "terms_version": "1.0"}` (both optional) | `SignUpPartnerUseCase` | `campaign_id`, `code`, `share_link`, `created` (false: a partner already, nothing made) | 409 `16003`: the account's Telegram login is another account's partner; 409 `16018`: a new partner without the current Partner Terms version (see "The Partner Terms") |
| `POST /v1/partner/terms` `{"terms_version": "1.0"}` | `AcceptPartnerTermsUseCase` | `campaign_id`, `terms_version`, `accepted_at` | 404 `16004`; 409 `16018`: not the current version, or the catalogue names none |
| `PUT /v1/partner/wallet` `{"wallet": "0x..."}` | `SetPartnerWalletUseCase` | `campaign_id`, `wallet`, `changed` | 422 `16005`: no address for USDC on Polygon (PoS), nothing written |
| `POST /v1/partner/payout` | `RequestPartnerPayoutUseCase` | `payout`, `payout_within_days` | 409 `16006`: a request is open, no wallet, or below the minimum |
| `PUT /v1/partner/profile` `{"display_name": "Anna Tech"}` (null or blank clears it) | `SetPartnerDisplayNameUseCase` | `campaign_id`, `display_name`, `changed` | 422 `16012`: no display name, nothing written |
| `GET /v1/partner/links` | `ListPartnerLinksUseCase` | `links`, `unattributed`, `max_links` (see "Tracked links") | 404 `16004` |
| `POST /v1/partner/links` `{"name": "YouTube video 12 Dec"}` | `CreatePartnerLinkUseCase` | The link (`slug`, `name`, `url`, `start_param`, `created_at`, `clicks`, `entries`, `paying_accounts`) | 422 `16013`: blank or longer than 60; 409 `16014`: 50 active links; 409 `16016`: the campaign has no code |
| `DELETE /v1/partner/links/{slug}` | `ArchivePartnerLinkUseCase` | `slug`, `archived_at` | 404 `16015`: no active link with the slug |
| `GET /v1/partner/keys` | `ListPartnerKeysUseCase` | `keys` (see "Keys from the operator") | 404 `16004` |

Errors are `{"meta": null, "errors": [{"code": 16005, "title": "InvalidWallet", "detail": "Not a USDC address on Polygon (PoS)", ...}]}`.
Amounts are JSON strings of decimals (`"3.5"`, `"0"`), times ISO 8601 in UTC (`"2027-02-15T00:00:00Z"`).

The overview (`PartnerOverviewResponse`), over all time:

| Field | What it is |
|---|---|
| `code`, `share_link` | The campaign's first promo code and its `/r/<code>` page; none for an invited campaign without a promo code |
| `display_name` | The name the follower page shows (see "The display name"); none: the page names nobody |
| `stats` | The report's counts of the campaign: `accounts_entered` (customers who entered the code), `paying_accounts`, `sales`, `refunds`, `net_revenue_usd`, `share_usd` (earned), `payable_usd` |
| `pending_usd`, `next_payable_at` | The share earned but not payable yet, and when the oldest of it becomes payable (`payoutDelayDays` after the end of its month); `null` when nothing is pending |
| `paid_usd`, `requested_usd`, `available_usd` | See "Balance" |
| `payout_state`, `open_request`, `wallet` | See "States". `wallet` is `null` while the stored address is a TRC-20 one |
| `wallet_outdated` | The stored address is a TRC-20 one from the USDT payouts: it is never paid to, and the cabinet asks for a USDC address |
| `minimum_payout_usd`, `payout_delay_days`, `payout_within_days`, `full_share_payments`, `full_share_percent`, `later_share_percent` | The terms |
| `terms_version`, `terms_accepted` | The current Partner Terms version (`null`: none asked) and whether the account accepted it (`true` when none is asked); `false`: the cabinet asks the partner to accept |
| `recent_sales` | The latest 20 sales and refunds, newest first: `occurred_at`, `kind`, `payment_number`, `share_percent`, `share_usd`, `net_revenue_usd`. No account, no transaction |
| `payouts` | Every payout request, newest first: `uuid`, `amount_usd`, `wallet`, `status`, `requested_at`, `due_by`, `decided_at`, `tx_hash`, `reason`. Not the operator |

Without a token, for the site's follower page (`partner_public_rate_limiter`: per client address,
`RATE_LIMIT_PARTNER_PUBLIC_REQUESTS` a `RATE_LIMIT_PARTNER_PUBLIC_WINDOW`, always on, open when Redis is down):

| Route | Use case | Answer |
|---|---|---|
| `GET /v1/partner/public/{code}` | `PartnerPublicUseCase` | Always 200 `{"display_name": "Anna Tech" or null, "premium_trial_days": 30 or null}`; the days are the catalogue's, the same for every code |
| `POST /v1/partner/public/{code}/links/{slug}/click` | `RecordPartnerLinkClickUseCase` | Always 200 `{}` (see "Tracked links") |

### The Partner Terms

The written terms of the program (the site's `/<locale>/partners/terms`, from the private assets)
have a version; the catalogue's `partners.termsVersion` (duality-config 8.3.0) is the current one,
the only place it is set. With it:

- A **new partner** accepts it to get a code: the site sends `terms_version` with the signup (the
  cabinet's checkbox "I accept the Partner Terms v1.0"), the bot shows the terms link and an "I
  accept" button first (see "In the customer bot"). Without it, or with another version, the
  signup is refused (409 `16018`, `data.terms_version` = the current one) and nothing is made.
- A **partner already** (signed up before the terms, or before a newer version) keeps his code and
  cabinet; `GET /v1/partner` says `terms_accepted: false` and the cabinet (or `/partner` in the bot)
  asks him to accept, `POST /v1/partner/terms`.
- Every acceptance is a new entry of `partner_terms_acceptances`, never changed or removed:
  `user_id`, `campaign_id`, `terms_version`, `accepted_at`, `channel` (`web` or `bot`), and on the
  web `client_ip` (the `client_ip` helper: `X-Real-IP` of this deployment's nginx) and
  `user_agent` (cut at 512 characters). Index `terms_acceptance_user_version`.

Without `termsVersion` in the catalogue nothing is asked or recorded, so the catalogue and this
service deploy in either order. To publish a new version: publish its text, then raise
`termsVersion`; every partner is asked again.

The site's cabinet calls user-api from its server (a server action), so `client_ip` and
`user_agent` of a web acceptance are those of the site's server unless the site forwards the
browser's.

### The display name

A partner may choose the name his follower page shows: "<name> recommends Duality VPN"
(`model/partner/display_name.py`). It is trimmed and its inner whitespace made one space; it is 2 to 32
letters (any script), digits, spaces and `. _ - '`, and nothing that reads as an address (`://`, `www.`,
a dot before a letter such as `anna.com`). Null or blank clears it. It is stored as `partners.display_name`.

`GET /v1/partner/public/{code}` finds the code (any case) among the promo codes, its campaign among the
partner campaigns (`campaignPrefix`) and that campaign's partner. Text of no code's form, an unknown code, a
code of no partner campaign, a campaign without a partner and a partner without a name all answer the same
200 with `display_name` null, so the lookup tells nobody which codes exist: the page of an unknown code looks
like the page of a partner who chose no name.

### Tracked links

A partner makes a link per placement in the cabinet ("YouTube video 12 Dec"), up to 50 active at once
(`model/partner/link.py`, `usecases/api/partner/links.py`). Each gets a slug of 5 symbols
(`abcdefghjkmnpqrstuvwxyz23456789`, unique in the campaign, `partner_links.partner_link_slug_unique`), a page
`<TELEGRAM_SITE_URL>/r/<CODE>/<slug>` and a customer bot start parameter `<CODE>-<slug>`. A link the partner
removes is archived: it leaves the list, counts no more clicks and enters no more accounts, and what came through
it stays its own.

What a link counts:

- **Clicks.** The site reports each visit of the page (`POST /v1/partner/public/{code}/links/{slug}/click`), and
  the active link of the code's campaign gains one (`$inc`). Nothing of the visitor is stored. Every request gets
  the same answer, so it tells nobody which codes and links exist. Two limits: `partner_click_rate_limiter` per
  client address (`RATE_LIMIT_PARTNER_CLICK_REQUESTS` a `RATE_LIMIT_PARTNER_CLICK_WINDOW`, 429 over it), and
  `partner_link_click_cap` per link page (`RATE_LIMIT_PARTNER_LINK_CLICKS` a `RATE_LIMIT_PARTNER_LINK_CLICKS_WINDOW`,
  keyed by a digest of the code and slug), over which a click is answered and not counted. The site reports from
  its server, so the client address is mostly the site's own: the per-link cap is what bounds an inflated count.
- **Code entries** (`entries`). The page's Telegram button opens the customer bot with `<CODE>-<slug>`. The bot
  splits the parameter at its last hyphen; when the code is a partner's and the slug an active link of its
  campaign, it enters the code (as `/start <code>` does) and, once the code is applied, records the account in
  `partner_link_entries`, once per account and campaign (`partner_link_entry_unique`). Any other parameter is taken
  as before: a code with a hyphen (`SPRING-26`) is still one code. The whole parameter is the signup source.
- **Paying accounts** (`paying_accounts`). Of the accounts a link entered, those with a numbered sale of the
  campaign.

What a link cannot count: a follower who installs the app from the page and types the code under "Enter a code"
is the code's entry, not the link's (the apps do not read the store's install referrer); so is anyone who uses the
plain `/r/<CODE>` page. Payments are attributed by code (see "Recording"), never by link: a link's paying accounts
are only those it brought to the bot. `unattributed` is the campaign's `accounts_entered` and `paying_accounts`
less what came through any of its links, archived ones included.

| Collection | One document per | Fields |
|---|---|---|
| `partner_links` | link | `uuid`, `campaign_id`, `slug`, `name`, `created_at`, `clicks`, `archived_at` |
| `partner_link_entries` | account and campaign | `link_id`, `campaign_id`, `user_id`, `created_at` |

### Keys from the operator

An operator can give a partner voucher keys to give away (a giveaway in a video, keys for a contest). Keys are made
as for a reseller (`POST /v1/admin/voucher/batch` or `/voucher_batch`, [Vouchers](https://github.com/dualityvpn/backend/wiki/Vouchers)), then the batch is given to
the partner's campaign, an explicit act of its own (`src/usecases/api/admin/vouchers/partner.py`):

| Route (basic auth, `admin_rate_limiter`) | Use case | What it does | Refusals |
|---|---|---|---|
| `PUT /v1/admin/voucher/batch/{batch_id}/partner` `{"campaign_id": "creator_anna"}` | `GiveVoucherBatchToPartnerUseCase` | The batch is the campaign's (`voucher_batches.partner_campaign_id`, `partner_assigned_at`); the same partner again changes nothing | 400 `16001`: not a partner campaign; 404 `16017`: no partner has the campaign; 404 `15005`: no batch; 409 `15009`: the batch is another partner's |
| `DELETE /v1/admin/voucher/batch/{batch_id}/partner` | `TakeVoucherBatchFromPartnerUseCase` | The batch is no partner's: its keys leave the cabinet, and stay valid (revoke them to stop them) | 404 `15005` |

`GET /v1/partner/keys` (`ListPartnerKeysUseCase`) lists the keys of every batch given to the account's own campaign,
and no other: `key` (`XXXX-XXXX-XXXX-XXXX`), `product_id`, `access_level` and `period_months` (None when the product
left the catalogue), `status` (`active`, `redeemed`, `revoked`), `redeemed_at` and `given_at`. Active keys first, then
redeemed ones (latest first), then revoked ones. Who redeemed a key is never shown (no account, no `access_until`).
A batch revoked (`/v1/admin/voucher/batch/{batch_id}/revoke`) stays in the list, its unused keys `revoked`, so the
partner knows those keys no longer work.

**Sales.** A key's redemption reaches Adapty as a purchase of the `voucher` store, and the `voucher` store is never
counted (see "Recording"): giving keys adds no sale, no share and no attribution. An account that redeemed a partner's
key is the partner's customer only as any account is: it entered the partner's code within `attributionWindowDays`
before its first paid store purchase. The nominal `voucher.reportedPrice` of its redeemed keys is allowed for in the
first-paid-purchase check, as for any redeemed key.

**Extra promo codes are not given through the cabinet.** An operator can already make more promo codes under a
partner's campaign with `POST /v1/admin/promo-code` (`campaign_id` `creator_<name>`), and every code of the campaign is
attributed to the partner. The cabinet shows the campaign's first code, which every follower can enter up to 100,000
times, so a second code adds nothing a partner needs to see.

### Self-signup

No operator is needed. `SignUpPartnerUseCase`, for an account:

1. An account that is a partner already (signed up, invited, or bound to its Telegram id before
   partners were accounts, see "Partners bound by Telegram id") gets its campaign back, and nothing
   is made.
2. An account whose Telegram login is another account's partner is refused (409, `16003`).
3. A code is chosen:
   - in the customer bot, the sender's Telegram username in capitals, when it is 4 to 12 letters
     and digits starting with a letter, does not start with `PARTNER` and is no voucher key;
   - else (always on the site) 7 random symbols of the referral alphabet (capitals and digits
     without `0 O 1 I`);
   - a code some promo or referral code has already (any case) is skipped, the next is tried (the
     username, then up to 10 random codes; none free: 500).
4. The campaign `<campaignPrefix><code in lower case>` is made for the account (`partners`,
   `user_id`, the account's Telegram id when it has one, `invite_id` None), then the code is made a
   promo code of that campaign (`ReferralService.create_promo_code`) giving `codeBonusPackage`, for
   up to 100,000 accounts, never expiring. A campaign taken already moves on to the next code; a
   code made by someone in between removes the campaign and moves on.
5. The answer: the campaign, the code and the share link `<TELEGRAM_SITE_URL>/r/<code>`. The
   operators get `PARTNER_SIGNED_UP` with the campaign and the code.

One campaign per account: the unique index `partners.partner_user_unique` keeps it when the same
account signs up twice at once (the second gets the first one's campaign).

### Partners bound by Telegram id

Campaigns bound in the customer bot before partners were accounts (operator invites, `/start
partner`) have a `telegram_id` and no `user_id`. Nothing is to be run for them: the first time an
account with that Telegram login uses any partner use case (the cabinet, signed in with Telegram,
or the bot), the campaign is claimed by it, in one conditional write (`user_id` set while it is
None). From then on the account is the partner. A partner who signed in to the site by e-mail only
(an account without that Telegram login) does not see the campaign; he signs in with Telegram once,
or an operator binds the campaign anew.

### In the customer bot

The bot finds or creates the sender's account (`EnsureTelegramAccountUseCase`) and runs the same
use cases for that account. If the account cannot be found or made, the answer is
`PARTNER_UNAVAILABLE`.

- `https://t.me/<bot>?start=partner` or `/start partner`: self-signup. While the catalogue names a
  Partner Terms version the sender has not accepted, the answer is the terms link
  (`<TELEGRAM_SITE_URL>/<language>/partners/terms`) and an "I accept the Partner Terms v1.0" button
  (`callback_data` `partner_terms:<version>`); the button signs him up with the acceptance recorded
  (`channel` `bot`). `/partner` of a partner who has not accepted it ends with the same link and
  button. A button of an older version shows the current terms again.
- `/start partner_<token>`: an operator's invite (see "Binding").
- `/partner`, `/partner_wallet <address>`, `/partner_payout`: see "Commands".

The bot also tells a partner when a payout is paid or rejected, at the Telegram id of the
partner's account. **A partner whose account has no Telegram login is not told** (the operator's
answer says so); until the site sends e-mail notices, the cabinet shows the payout's status and
the operators tell such a partner themselves.

### The share link

Share links and tracked links are built on `TELEGRAM_SITE_URL` (`share_link_of`, `links.py`), the same host the
customer bot's `/terms` opens. In production it is a dedicated host such as `https://links.example.com`, a mirror proxied
to the main site; it must not be a locale mirror such as `ru.example.com`, or partners hand out links to that locale.
The site's cabinet shows `share_link` and each link's `url` as the API returns them.

`https://dualityvpn.io/r/<CODE>` is a page of the site (`app/[locale]/r`):
"your friend gives you <codeBonusPackage's GB>" (with a premium trial in the catalogue: the days of Premium,
`premium_trial_days` of `GET /v1/partner/public/{code}`), the code with a copy button, "enter it in the app
under Enter a code", and the App Store, Google Play and Telegram bot buttons. The site does not ask
the backend whether the code exists, so the page tells nothing about which codes exist.

- The Telegram button opens `https://t.me/<bot>?start=<CODE>`. The customer bot records the
  parameter as the account's signup source, as before, and enters it as a code for the account with
  the "Enter a code" use case (`RedeemCodeUseCase`), so a follower who comes through the bot has the
  code entered without typing it (docs/TELEGRAM.md, `/start <code>`).
- The Google Play button carries the code in the install referrer (`utm_campaign=<CODE>`); the apps
  do not read it yet (see the site's README).
- In the apps the follower types the code under "Enter a code" (`POST /v1/code/redeem`).

### Self-dealing

The first `fullSharePayments` payments of a customer are shared at `fullSharePercent` (100%), so a
partner gains by buying through his own code. What is guarded:

- **His own account.** The partner's account is never his customer, and neither is any account whose
  Telegram login is the partner's Telegram id (`RecordPartnerSaleUseCase`, at the first paid
  purchase). That covers his account on the site, in the apps and in the bot, and an app account he
  signed into with his Telegram account, whichever way it entered the code.
- **Flags in `/payouts`** (`model/partner/review.py`, over all the campaign's sales), shown as
  `CHECK <flag>` on the request:
  - `first_payments_burst`: at least 3 customers, and more than half of their first payments
    within 24 hours of each other.
  - `shared_store_purchase`: one store purchase (one `original_transaction_id`) paid for two or more
    of the partner's accounts: one Apple ID or Google account behind several Duality accounts.

What cannot be seen: the store account (Apple ID, Google account) itself is not in the Adapty
event, so purchases from one person's store account into separate accounts with separate
subscriptions are not linked; nor are accounts made with other e-mails or other Telegram accounts,
or paid with other cards. The flags are for the operator to look before paying; nothing is refused
automatically.

### Binding

1. An operator sends `/partner_invite <campaign>` to the operator bot. The campaign must start
   with `campaignPrefix` (else refused) and `TELEGRAM_CUSTOMER_BOT_USERNAME` must be set (else
   refused). The answer is a link `https://t.me/<bot>?start=partner_<token>`: a random token of
   32 characters, of which only the SHA-256 is stored. It binds once, within 7 days.
2. The operator sends the link to the partner.
3. The partner opens it. The customer bot finds or creates the sender's account (the token is no
   signup source) and binds the campaign to that account and the sender's Telegram id, in the
   sender's Telegram language. The bot answers that the sender is the campaign's partner, and the operators get
   `PARTNER_BOUND` with the campaign.

| Case | Bot answer | Invite |
|---|---|---|
| Unknown token, used invite, expired invite | The link has expired or was used | Unchanged |
| The sender's account is the partner of another campaign | The account is linked to another campaign | Stays unused |
| The campaign is bound to another account | Bound to the sender's account; the wallet is cleared | Used |
| The campaign is bound to the sender's account (or Telegram id) already | Bound again; the wallet is kept | Used |

A campaign has one account and an account one campaign; a Telegram id is the partner of at most one. Moving a campaign to
another account takes a new invite. Of two openings of one invite at once, one write marks it used
and only that one binds.

### Commands

In a private chat with the customer bot, answered in en, es, pt or ru; each is what the cabinet does,
for the sender's account:

| Command | What it does |
|---|---|
| `/partner` | The campaign's code and share link (when it has a promo code), then the campaign over all time: accounts that entered the code, paying accounts, payments, refunds, the share earned, the payable share, paid, requested, available, the wallet. Then the next step (see "States") |
| `/partner_wallet <address>` | Sets the payout wallet. The address must be a TRC-20 address (else refused, nothing written). A new wallet is alerted to the operators as `PARTNER_WALLET_CHANGE` with the campaign, the wallet and the previous one. Without an address: how to set it |
| `/partner_payout` | Requests the payout of the whole available balance (see "Balance"). Answer: the amount, the wallet and the day it is paid by. Refused: the `/partner` answer, whose last line says why |

Anyone who is no partner gets "this command is for Duality partners; to become one, send /start partner" for each of them.

The counts are the report's (`counting.campaign_stats`), over every code entry and sale of the
campaign; the payable share is the share of the entries before `payable_before`.

### Balance

`available = payable share - paid - requested`, over all time:

- `payable share`: the share of every sale and refund of the campaign before `payable_before`;
- `paid`: the payouts marked paid;
- `requested`: the open request. A rejected request is no longer subtracted, so its amount is back.

A refund after a payout lowers the payable share, and the balance stays below what was paid until
later sales make it up.

### States

| State | When | Last line of `/partner` |
|---|---|---|
| `requested` | A request is open | The request's amount and the day it is paid by |
| `no_wallet` | No wallet set, or only a TRC-20 address (`wallet_outdated`) | How to set the wallet; with a TRC-20 address, that we pay in USDC on Polygon (PoS) now and it has to be set again |
| `below_minimum` | Available is below `minimumPayoutUsd`, or not above 0 | The minimum and `payoutDelayDays` |
| `available` | Otherwise | `/partner_payout`, paid within `payoutWithinDays` |

Only `available` lets `/partner_payout` record a request.

### Payout requests

A request holds the amount (the whole available balance), the wallet as it was then (a wallet
changed later does not change it) and the time. The operators get `PARTNER_PAYOUT_REQUESTED` with
the request id, campaign, amount, wallet and the day it is due (`payoutWithinDays` after the
request). A campaign has at most one open request: two requests at once both read the balance, and
the unique index `partner_payouts.payout_open_unique` keeps one; the other is refused.

In the operator bot (`TELEGRAM_SUPER_USERS`):

| Command | What it does |
|---|---|
| `/payouts` | The open requests, oldest first: id, campaign, amount, wallet, day requested, day due; a request past its day is `OVERDUE`; the flags of "Self-dealing" and `wallet_not_payable` (a request made to a TRC-20 address: reject it) as `CHECK <flag>` |
| `/payout_paid <request id> <tx hash>` | Marks an open request paid with the Polygon transaction id (`0x` and 64 hex digits, else refused), the operator's username and the time. A request made to a TRC-20 address is refused (`16005`): reject it instead. The partner is told in the customer bot (when his account has a Telegram login) |
| `/payout_reject <request id> <reason>` | Marks an open request rejected with the reason (the rest of the line). The partner is told, with the reason |

A request paid or rejected already is refused (409); an unknown id is not found (404). When the
partner cannot be told (no partner bound, Telegram refused), the operator's answer says so.

| Collection | One document per | Fields |
|---|---|---|
| `partner_invites` | invite | `uuid`, `campaign_id`, `token_hash`, `created_by`, `created_at`, `expires_ts`, `used_ts` |
| `partners` | partner campaign | `campaign_id`, `user_id` (None: bound by Telegram id, not claimed yet), `telegram_id` (None: the account has no Telegram login), `language_code`, `invite_id` (None: signed up by himself), `bound_at`, `wallet`, `wallet_set_at`, `display_name` (None: the follower page names nobody) |
| `partner_payouts` | payout request | `uuid`, `campaign_id`, `amount_usd`, `wallet`, `status` (`requested` / `paid` / `rejected`), `requested_at`, `requested_ts`, `decided_by`, `decided_at`, `tx_hash`, `reason` |

Indexes:

- `partners.partner_campaign_unique`
- `partners.partner_user_unique` (partners with an account) and `partners.partner_telegram_id_unique`
  (partners with a Telegram id); partial, so partners without a Telegram id do not collide
- `partner_invites.invite_token_unique`
- `partner_payouts.payout_uuid_unique`, `partner_payouts.payout_campaign`
- `partner_payouts.payout_open_unique` (requests with `status` `requested`)

The indexes `partner_wallets.campaign_id_unique` and `partners.partner_telegram_unique` (unique over
every Telegram id, null included) are dropped at start-up, by name.

### Validation

A wallet is an address for USDC on Polygon (PoS), `src/model/partner/wallet.py`: `0x` and 40 hex
digits, not the zero address. An address in mixed case carries the EIP-55 checksum and must match
it (Keccak-256 of the lowercase hex, computed in the module, no extra dependency); an address all in
lowercase or all in uppercase has no checksum and is accepted. A TRC-20 address is refused.
Surrounding spaces are trimmed. A Polygon transaction id is `0x` and 64 hex digits.

### Wallets set before USDC

Payouts moved from USDT on Tron (TRC-20) to USDC on Polygon (PoS). The stored data is not migrated:
`partners.wallet` keeps whatever the partner set. A stored address that is not an EVM address is
treated as no wallet (`Partner.payout_wallet` is `None`, `Partner.wallet_outdated` is true):

- the overview answers `wallet: null`, `wallet_outdated: true` and `payout_state: no_wallet`; the
  site's cabinet and the bot's `/partner` ask for a USDC address on Polygon (PoS);
- no payout can be requested until the partner sets one; the partner report shows no wallet;
- an open request made before the move keeps its TRC-20 address. `/payouts` flags it
  `wallet_not_payable`, `/payout_paid` refuses it, and the operator rejects it with a reason; the
  amount goes back to the balance and the partner requests again once a USDC address is set.

## The follower's premium trial

An account that enters a partner's code gets a subscription period free: the optional
`followerPremiumTrial` block of the catalogue's `partners` (private assets: 30 days of
`premium_monthly`, reported at 0 USD). It takes the place of the code's package (`codeBonusPackage`).
The decision is made from the code's campaign (`campaignPrefix`), not from the package stored on the
code, so codes handed out before give it too.

`ReferralService.distribute_rewards` asks `GivePremiumTrialUseCase` (`usecases/api/partner/premium_trial.py`)
for every promo code entry with a partner campaign, on signup (`ProcessReferralUseCase`) and in the
"Enter a code" field (`ApplyReferralCodeUseCase`, `RedeemCodeUseCase`). Their answers carry
`premium_until` (the end of the trial; null: none given, the package was given as before).

| Case | Answer |
|---|---|
| The catalogue has no `followerPremiumTrial` | none, the package |
| A running subscription (any store) or lifetime access | none, the package (which skips unlimited accounts): the period would overwrite or end the tier the account pays for |
| The partner's own account | none, the package |
| The account had a premium trial before (any partner's code) | none, the package: once per account, ever |
| Another account was given one on a device this account has now | none, the package |
| Otherwise | the trial |

- **Once per account.** `partner_premium_trials` holds one document per account (unique index
  `premium_trial_user_unique`), written before Adapty is called: of two entries at once one gets
  it. A person's referral code gives its trial from the same collection (see "A person's referral
  code"), so an account gets one trial, whichever code. When Adapty refuses the period the document is removed (the account may get it later), the
  failure is alerted (`PREMIUM_TRIAL_NOT_GIVEN`) and the code gives its package.
- **Once per device, best effort.** The document keeps the account's `devices` ids at that moment
  (`POST /v1/profile/device`: the APNs / FCM push token). Another account that has one of them gets
  none; the unique index `premium_trial_device_unique` (partial: accounts without a device do not
  collide) lets one of two accounts on one device at once through. A push token is not a hardware id: a reinstall can change it, and the web and Telegram have
  none, so this only stops the plain "new account on the same phone".
- **Adapty.** The period is registered like a voucher redemption (`register_custom_store_period`,
  shared with `AdaptyVoucherGrant`): the custom store `voucher`, the product's custom store id
  (already set up for vouchers, so nothing new in the dashboard), one non-renewing period from now
  for `days`, at `reportedPrice` / `reportedCurrency`. The transaction id is
  `partner-trial-<account id hex>`: a retry registers the same period, never a second one, and it
  is no voucher's id. Adapty's webhook writes the tier; `recorded_purchase` finds the trial by the
  transaction id, so its expiry ends the tier and the account is on the free plan again.
- **No sale, no share, no reward.** The `voucher` store is no partner's sale (see "Recording"); the
  trial's price is allowed for in the first-paid-purchase check, so the follower's later first paid
  purchase is still attributed to the partner and keeps the follower discount. The webhook gives a
  referrer no reward for it: no purchase in the `voucher` store earns one (`RewardReferrerUseCase`).

| Collection | One document per | Fields |
|---|---|---|
| `partner_premium_trials` | account given the trial | `user_id`, `campaign_id` (null: a person's referral code), `product_id`, `transaction_id`, `device_ids`, `granted_at`, `access_until` |

Indexes: `premium_trial_user_unique`, `premium_trial_transaction_unique`, `premium_trial_device_unique`.

## A person's referral code

A person's referral code (`code_type` `user_referral`, not a promo code) gives premium when the
catalogue's `referral` block has `referredPremiumDays`, `referrerPremiumDays` and
`referrerRewardsPerYear` (from duality-config 9.1.0): periods of the subscription of
`followerPremiumTrial`, at its reported price. Entering the code gives nothing at once
(`ReferralService.reward_code_entry`); its answers carry `premium_days_on_connection`.

- **The friend, at the first VPN connection.** A config served (`POST /v3/vpn/config`, and the
  subscription URL) calls `ReferralService.reward_first_connection`: the entry's reward is taken in
  one step (`reward_granted_at`), then `GivePremiumTrialUseCase` gives `referredPremiumDays` with the
  partner trial's rules (once per account and device, either code). A running subscription, an
  account that signed up (`joined_on`, UTC) before the catalogue's `referredJoinedFrom` (duality-config
  9.2.0; absent or null: no limit; refusal `joined_before`), or a catalogue without the premium,
  gives the code's package instead; a device that had a trial gives nothing. The sign-up date is a
  rule of a person's code only: a partner's code gives its trial to any account. When Adapty refuses
  the period the reward waits for the next connection (`PREMIUM_TRIAL_NOT_GIVEN`).
- **The referrer, at the friend's first payment.** The entry stores a `deferred_referrer_rewards`
  document `awaiting_payment`. `RewardReferrerUseCase` (webhook `subscription_started`,
  `trial_converted`, `non_subscription_purchase`; production, not the `voucher` store) settles it
  once: `expired` when it is not the account's first paid purchase ever (the partners' check) or the
  referrer earned `referrerRewardsPerYear` rewards in that calendar year (UTC), else `pending` and
  given at once: `referrerPremiumDays` registered like the trial under
  `referral-reward-<reward id hex>` (`claimed`). A referrer with a running subscription or lifetime
  access keeps it `pending` and claims it when that ends
  (`POST /v1/referral/deferred_rewards/{id}/claim`). A failure is alerted
  (`REFERRER_REWARD_NOT_GIVEN`) and the reward stays `pending`. A renewal earns nothing.
- **Not from the referrer's own account.** Two accounts are one person's when they share a device (a
  `devices` id) or their addresses name one person (`mailbox_owner` in `model/account/account.py`: the
  local part lowercased, without a `+tag`, without dots at gmail.com and googlemail.com, whatever the
  domain; a Telegram placeholder names nobody). `UserAccount.is_same_person_as` decides it,
  `ReferralService.is_referrers_own_account` asks it of the code's referrer and the account:
  - at the entry (`validate_referral_code`): refused with `13203` (`SelfReferralNotAllowed`), the code is not spent;
  - at the first connection, and at the first payment when it comes first (devices may be reported after
    the entry): `refuse_own_account_entry` marks the entry `invalid` (no connection takes it again), gives
    the account neither the trial nor the package, refuses the referrer's reward (`refused`, never earned)
    and alerts `REFERRAL_OWN_ACCOUNT_ENTRY` with the entry's and the account's ids.

  A partner's code keeps its own rule (the partner's account and Telegram login, "Self-dealing"); the
  address rule is not applied to it, since a partner's many followers share common local parts.
- **The apps.** `GET /v1/referral/codes/active` answers each code's `share_url` (the site's
  `/r/<CODE>`, as a partner's) and `premium`: the three numbers and `referrer_rewards_left` this year.

Indexes: `deferred_reward_referred_status`, `deferred_reward_referrer_year`, `deferred_reward_transaction`.

## The follower discount

An account that entered a partner's code can get a discount on its first paid purchase (like a
creator's "-50 %" code). The terms are the optional `followerDiscount` block of the catalogue's
`partners` block (duality-config 8.1.0): `percent`, and per payment rail where the discount is set
up (`stripeCouponId`, `appStoreOfferId`, `playOfferId`: null means that rail sells at the full
price; `telegramStars`: on or off). Without the block nothing is discounted anywhere.

### Who holds it

`FollowerDiscountUseCase` (`src/usecases/api/partner/follower_discount.py`). An account holds the
discount while a purchase now would be attributed to the partner (see "Recording"):

- it entered a partner's code (`campaignPrefix`) at most `attributionWindowDays` ago; the latest
  such entry counts, and the discount ends `attributionWindowDays` after it (`expires_at`);
- no paid purchase has decided its partner yet (no `partner_accounts` document);
- its Adapty profile has no revenue beyond the nominal price of its redeemed voucher keys (an
  account Adapty has no profile of never paid). The profile is read only for an account with a
  partner's entry in the window; when it cannot be read the answer is "no discount";
- it is not the partner's own account (see "Self-dealing").

`GET /v1/code/discount` (user token, scope `profile_read`) answers it for the token's account:

```json
{"active": true, "percent": 50, "expires_at": "2027-01-08T10:00:00Z",
 "stripe_coupon_id": "follower_50", "app_store_offer_id": null, "play_offer_id": null,
 "telegram_stars": true}
```

`active` false: no discount, every other field empty (`telegram_stars` false).

### Telegram Stars

With `telegramStars` on, for an account that holds the discount:

- `GET /v1/telegram/stars/products` gives `offer_price_stars`: the price less `percent`, rounded
  half up to a whole Star (duality-config `discounted_stars`); null otherwise.
- `POST /v1/telegram/stars/invoice` makes a **one-off** invoice (no `subscription_period`) of one
  period at that price. Its payload is `dv3:<product>:<account>:<nonce>:<percent>`. A Stars
  subscription renews at the price of its invoice, so the discounted month is never a
  subscription: it ends after 30 days, and the follower subscribes at the full price (the bot's
  usual rules: a new Stars subscription within 3 days of the end).
- Precheck takes a `dv3` invoice only for its amount at its percent, and only while the account
  still holds the discount (`offer_ended` otherwise), so a saved discounted link cannot be paid
  after the first purchase. A charge Telegram has taken is granted at the price its invoice says.
- Adapty records the charge at the product's USD price less the invoice's percent (rounded to the
  cent), so the partner's share is of what was paid.

The Mini App (the site's `app/[locale]/telegram/(app)/plans`) has to show `offer_price_stars` before `telegramStars`
is turned on; until then the Telegram payment sheet would ask less than the button says.

### The partner's share of a discounted payment

Nothing changes in the counting: `share_usd` is `share_percent` of the event's `net_revenue_usd`,
and every store reports the price actually paid. An App Store offer, a Play offer and a Stripe
coupon lower the transaction's price, so Adapty's `price_usd`, `proceeds_usd` and
`net_revenue_usd` are already the discounted ones. Stars were the exception (we reported the
catalogue's price to Adapty); a discounted Stars charge is reported at its discounted price. A
payment with a payment method is reported at the amount charged, so a discount there would reach the
share by itself. The first-paid-purchase check (`is_first_paid_purchase`) compares the profile's
revenue with the event's own price, so a discounted first purchase is still a first purchase.

### On the website (Stripe)

The site sells subscriptions through Stripe Checkout. Its server route
`app/api/checkout_sessions/route.ts` creates the session; the browser only sends the price id.

**Design.** The route asks `GET /v1/code/discount` on the server, with the signed-in user's
`access_token`, next to the `GET /v1/profile` it already makes for the buyer. When the answer has
a `stripe_coupon_id` (it has one only when `active`), the session gets
`discounts: [{coupon: stripe_coupon_id}]`. Nothing from the browser decides the discount, and the
site holds no rule: "which coupon, if any" is user-api's answer, and the site only passes it on.

Alternatives considered:

- **user-api creates the Checkout Session** (the site's route would only forward the price id).
  Then the decision and its use would sit in one process, but user-api would need a Stripe key that
  can write (Vault), the site's return addresses (`/success`, `/profile/plans`), and the price ids
  it may sell; the session's parameters would move out of the site's checkout, which owns the rest
  of the payment flow (`/api/checkout/verify`, `/success`). More moved, nothing less duplicated:
  rejected.
- **The site computes eligibility itself** (reads the code entries or the catalogue): a second
  copy of `FollowerDiscountUseCase`. Rejected.
- **A Stripe promotion code per partner** typed by the follower at checkout
  (`allow_promotion_codes`): Stripe would not know the account's state (window, first purchase,
  own account), and the code would work for anyone who has it. Rejected.

**Promotion codes.** The route does not set `allow_promotion_codes` and stays that way: the
follower's coupon is the only discount on the web, applied by the server. Stripe takes one discount
per session ("Checkout Sessions currently support up to one coupon or promotion code"), so if
promotion codes are ever wanted, they can be offered only on a session without a follower coupon.

**The price on the site.** The plans page (`/profile/plans`) and the plans section of the landing
and `/pricing` read the same answer through the site's `GET /api/checkout/discount`: the same
server function the checkout route calls (`currentWebDiscount`), reduced to the percent the coupon
takes off (`{"percent": 50}`, or `null`). For an account that holds a discount with a coupon,
each plan shows the Stripe price less `percent`, the full price struck through, and "first payment"
(the coupon is `duration: once`). The amount is computed the way Stripe applies a `percent_off`
coupon to a price: the discount (price in cents x percent / 100) is rounded to a whole cent and
taken off. Stripe does not document how it rounds half a cent; the owner checks one test-mode
checkout of a 50 % coupon on an odd-cent price before launch (below). Without a coupon the site
shows the full price, even when the account holds the discount on another rail.

**Attribution and the share.** Unchanged. The session keeps `metadata.customer_user_id` (and
`client_reference_id`), which Adapty's Stripe integration uses to put the payment on the account's
profile. Adapty records the amount Stripe charged ("Revenue in Adapty is the amount that Stripe
charged, after any coupon or promo code discount", adapty.io/docs/stripe), so its webhook carries
the discounted `price_usd` and `net_revenue_usd`, `RecordPartnerSaleUseCase` attributes the
payment as for any rail, and the share is of the discounted net.

### In the apps: the Adapty attribute

The apps fetch their paywall per placement, and Adapty picks the paywall by the audience (segment)
the profile is in. user-api marks a follower on the Adapty profile with a custom attribute, so an
audience can show the follower paywall with discounted products without a new app build.

**The attribute.** `partner_follower_discount`, a **number**: the `percent` while the account holds
the discount, removed (`null`) otherwise. A number rather than a string, because Adapty's segment
filters on a number attribute with comparisons (`>`, `>=`, `between`) and a string attribute only
from a predefined list of values; the percent rather than `1`, so a later change of the percent
can get its own paywall.

**Why not an expiry date in the attribute.** Adapty's segments filter a custom attribute against a
fixed value only (String or Number type; there is no date type, and the relative ranges like "last
7 days" are for built-in dates such as Last seen). A timestamp could not express "the window has
not ended yet" without a moving "now", so the attribute is removed when the window ends.

**When it is written.** `SyncFollowerAttributeUseCase` (`src/usecases/api/partner/follower_attribute.py`)
asks `FollowerDiscountUseCase` for the account's discount now and writes what it says: the percent,
or `null`. It never decides on its own, so the attribute cannot disagree with the discount the site,
the bot and the precheck see. It runs as a background job (`tasks/adapty/follower_attribute.py`,
arq, the same queue and retry shape as the Adapty profile job) at three moments:

| Moment | Who schedules it | Result |
|---|---|---|
| A partner's code is entered | `ReferralService.process_referral` (every path: `/v1/code/redeem`, `/v1/referral/apply`, sign-up with a code) | set (when the account holds the discount) |
| The account's first paid purchase decides its partner | `RecordPartnerSaleUseCase` (Adapty webhook), when the purchase is attributed | removed |
| The window ends | The job itself: a write that sets the attribute schedules the next run just after `expires_at` | removed (or kept, if a later code entry opened a new window) |

- **Idempotent.** Each run writes the state it computed (`PATCH /profile/` sets a value, or `null`
  removes it); a repeated run writes the same thing. The window-end run has the job id
  `follower-attribute:<account>:<expires_at>`, so one window gets one such run however often the
  attribute is set.
- **No profile yet.** An account that entered the code on the site or in the bot before opening an
  app has no Adapty profile (`PATCH` answers 404). Setting the attribute then creates the profile
  (the same `POST /profile/` the sign-up job makes) and writes again; the app's
  `Adapty.identify(account id)` later lands on that profile. Removing it from an account without a
  profile is nothing to do.
- **Failures** never reach code redemption or the webhook: scheduling is best effort (logged), and
  the job retries a failed Adapty call 4 times (1, 2, 3 minutes apart) and then alerts
  `FOLLOWER_ATTRIBUTE_NOT_WRITTEN`. The window-end run is scheduled before an attribute is set, so
  a set is never left without its removal.
- **Off** when the catalogue has no `followerDiscount` (nothing is scheduled) or user-api has no
  `ADAPTY_SECRET_KEY` (the job is skipped).
- **Order.** Two runs for one account close together (a code entered seconds before a purchase)
  each write the state at their own moment; the later state wins unless the runs overlap, and the
  window-end run removes a leftover. The apps read the attribute on their next profile or paywall
  fetch; Adapty does not document how soon a segment sees a change.

### Owner setup

Nothing below is done by the code. Order: Stripe and the stores first, then the catalogue, then
the Adapty dashboard.

**1. Stripe coupon** (live mode; the 4 VPN plan products only, since the Stripe account also sells
other apps). List the plan products, then create the coupon with their ids:

```sh
stripe products list --live --limit 100 --active=true -d "expand[]=data.default_price" \
  | jq -r '.data[] | select(.metadata.planType=="basic" or .metadata.planType=="premium") | "\(.id) \(.name)"'

stripe coupons create --live \
  -d id=follower_50 \
  -d percent_off=50 \
  -d duration=once \
  -d "name=Partner code: 50% off the first payment" \
  -d "applies_to[products][0]=prod_BASIC_MONTH" \
  -d "applies_to[products][1]=prod_BASIC_YEAR" \
  -d "applies_to[products][2]=prod_PREMIUM_MONTH" \
  -d "applies_to[products][3]=prod_PREMIUM_YEAR"
```

`percent_off` must equal the catalogue's `percent`. Before the live coupon, run the same command
without `--live` and with test-mode products, buy a basic month through a test-mode checkout of the
site, and check that Stripe charges what the plans page shows (the half-cent rounding).

**2. App Store** (per "Per-rail feasibility" in user-api#193: promotional offers are only for
existing or lapsed subscribers). For each discounted subscription, a follower variant product in the
same subscription group, with an introductory offer "Pay up front" or "Pay as you go" for 1 period
at the discounted price. A follower variant replaces the 7-day trial for followers (one
introductory offer per group per user). Put the variants into Adapty as products (Adapty applies an
introductory offer by itself; "show a paywall with this product only to users who are eligible").

**3. Google Play.** On each discounted base plan, an offer with eligibility "Developer determined",
one phase "Single payment" for 1 period at the discount, under one offer id (the same on every base
plan). In Adapty: each product, Edit, "+", "Add offers", the Play Store Offer ID.

**4. Catalogue.** `partners.followerDiscount` in plans.json: `percent: 50`,
`stripeCouponId: "follower_50"`, `playOfferId` (the Play offer id above), `appStoreOfferId` (the
reference of the follower variants' introductory offer, or null while there is none),
`telegramStars: false` (the Mini App does not show `offer_price_stars` yet). No code acts on the two
store ids: `GET /v1/code/discount` reports them, and the follower paywall is what sells the offers.
The attribute is written whenever the account holds the discount, whichever rails are set up.

**5. Adapty dashboard.**

1. App settings, Custom attributes (or create it from the segment): key `partner_follower_discount`,
   type **Number**.
2. Profiles & Segments, new segment "Partner followers": custom attribute
   `partner_follower_discount` `>=` `1`.
3. A paywall "Follower" (copy of the current one) whose products are the follower variants (App
   Store) and the base plans with the offer selected from the product's Offer list (Google Play).
4. On every placement that sells (each paywall placement the apps fetch): Add audience, segment
   "Partner followers", paywall "Follower". Priority above "All users" (it is always last).
5. Check with a test account: enter a partner's code, wait for the job (seconds), relaunch the app,
   the placement shows the follower paywall; after a purchase or the window, the usual one.
