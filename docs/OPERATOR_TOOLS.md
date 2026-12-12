# Server status and operator tools

What the backend knows about the state of its servers and regions, where each piece comes from,
how often it is refreshed, and how an operator sees and changes it: the admin HTTP API, the
operator Telegram bot and the herald channel. Read from the code of this repository; how servers
are chosen for a client is in [`ROUTING.md`](ROUTING.md).

## What is kept, and where

| Data | Per | Kept in | Written by | Refreshed |
|---|---|---|---|---|
| `is_deployed`, `is_available`, `is_premium`, `is_bridge`, country | server | MongoDB `servers` (`src/model/vpn/server.py`) | Registration, the admin API, the operator bot, the destroy hook | Only when one of these acts |
| `is_available`, `is_premium`, list of server ids | region | MongoDB `regions` (`src/model/vpn/region.py`) | Region creation, the admin API, the operator bot, registration | Same |
| Online, latency, host label | server | Not stored. Read from an external status service each time a screen asks (`src/adapters/status/client.py`) | The status service | On every read |
| Bytes in and out since the counter was created, total and per credential | server | Redis `usage:VPNProtocol.xray_duality:<country>:<server id>`, expires 7 days after the last write (`src/tasks/vpn_management/traffic_monitor.py`) | The heartbeat | Every heartbeat pass |
| Bytes per server, per account, per moment | event | ClickHouse table `traffic_events` (`server_id`, `duality_id`, `uplink`, `downlink`) | The heartbeat, only with `TRAFFIC_LOG_ENABLED` | Every heartbeat pass, written in batches |
| Bytes used in the current period, suspended flag | account | Redis (`src/model/cache/user.py`, `src/interfaces/user/`) | The heartbeat, only with `TRAFFIC_CONTROL_ENABLED` | Every heartbeat pass |
| Free accesses in the pool | server | Counted in MongoDB `access` on request (`src/interfaces/vpn/access_pool.py`) | The heartbeat fills it, connects take from it | When asked |

A region has no state of its own beyond its flags and its list. Its traffic in the bot is the sum
of the ClickHouse rows of the servers in its list.

### The heartbeat

The `heartbeat` process (`src/application/heartbeat/`) runs a pass every
`TRAFFIC_MONITOR_HEARTBEAT` seconds (default 60). A pass:

1. Reads traffic, when `TRAFFIC_CONTROL_ENABLED` or `TRAFFIC_LOG_ENABLED` is on. The servers read
   are the ones the status service lists; when the status service cannot be asked, every deployed
   Xray server. For each, `GET /api/v1/stats/combined?reset=true` on the node's gateway; the
   difference is added to the server's Redis counters and put on the Redis stream
   `traffic:stream`, one entry per account with traffic.
2. Resets the periods of the accounts that are due.
3. Fills the access pools, when `ACCESS_POOL_ENABLED`.

A consumer in the same process reads the stream: it writes every entry to ClickHouse when
`TRAFFIC_LOG_ENABLED`, and, when `TRAFFIC_CONTROL_ENABLED`, adds it to the account's usage and
suspends the account when the limit is reached. Entries from a bridge are written to ClickHouse
but not added to the account.

`TRAFFIC_MONITOR_ENABLED` exists in `src/settings.py` but no code reads it.

### The status service

Health is measured outside the backend. The backend publishes the list of servers to probe:
`GET /v1/system/discover/xrayduality/subscribe?access_key=<DISCOVERY_KEY>` answers with base64
`trojan://` links, one per deployed Xray server, made with a system account's credentials and
named `<first label of the host name>:<server id>`. A checker probes them and answers
`GET https://<APP_DOMAIN>/status/api/v1/proxies` with `name`, `online`, `latencyMs` and `server`
per entry; the backend reads that with the basic auth pair `STATUS_SERVICE`. The checker is not
part of this repository; the endpoint's description names xray-checker.

The health result is shown to the operator and decides which servers the heartbeat reads. It
does not take a server out of client configurations.

## Admin HTTP API

Basic auth with `MANAGEMENT_USER` and `MANAGEMENT_PASSWORD`; `/docs` on a running instance has the
request and response models.

| Action | Request | Bot equivalent |
|---|---|---|
| List servers (deployed only) | `GET /v1/admin/server/list` | `/servers` |
| One server | `GET /v1/admin/server/{server_id}` | `/server <uuid>` |
| Enable, disable a server | `POST /v1/admin/server/{server_id}/enable`, `/disable` | Server screen |
| List regions | `GET /v1/admin/region/list` | `/regions` |
| Create a region | `POST /v1/admin/region` with `country_code`, `is_premium` | none |
| Enable, disable a region | `POST /v1/admin/region/{region_id}/enable`, `/disable` | Region screen |
| Add a server to a region, remove it | `POST /v1/admin/region/{region_id}/add/{server_id}`, `/remove/{server_id}` | Region servers screen |
| Pool level per server | `GET /v1/admin/pool/status` | none |
| Voucher batches: make, list with counts, revoke a batch or a key | `POST /v1/admin/voucher/batch`, `GET /v1/admin/voucher/batch/list`, `POST /v1/admin/voucher/batch/{batch_id}/revoke`, `POST /v1/admin/voucher/key/revoke`, give a batch to a partner or take it back `PUT`/`DELETE /v1/admin/voucher/batch/{batch_id}/partner` ([`VOUCHERS.md`](VOUCHERS.md), [`PARTNERS.md`](PARTNERS.md)) | `/voucher_batch`, `/voucher_stats` |
| Partner sales, the partner's share and payout wallet per partner campaign for a period | `GET /v1/admin/partners/stats` ([`PARTNERS.md`](PARTNERS.md)) | `/partner_stats` |
| Invite a partner: bind a partner campaign to a Telegram account | none | `/partner_invite` |
| Partners' payout requests: list, mark paid, reject | none | `/payouts`, `/payout_paid`, `/payout_reject` |
| Health of every server | none | `/status` |
| Traffic by server, region, account; top accounts | none | `/data_report`, region and server reports |

Moving a server to another region is a remove and an add, in either tool.

## The operator bot

### Setup

The bot runs inside the heartbeat process, with long polling, when `TELEGRAM_OFFICER_ENABLED` is
on and `TELEGRAM_HERALD_TOKEN` is set (`src/application/heartbeat/start.py`). It uses the herald's
token. Commands are answered only for the Telegram user names in `TELEGRAM_SUPER_USERS`
(`src/adapters/telegram/handlers/base.py`).

What each part needs:

| Part | Needs |
|---|---|
| Region list, region enable and disable, add and remove servers | MongoDB only |
| Server list, server screen, health, region's server list | The status service (`STATUS_SERVICE`) |
| Region screen, traffic reports, top accounts by server or region | ClickHouse with `TRAFFIC_LOG_ENABLED` |
| `/top_users` | Redis per-account counters, filled with `TRAFFIC_CONTROL_ENABLED` |

### Commands

From `/start` (`src/adapters/telegram/handlers/system_status.py`):

| Command | What it shows |
|---|---|
| `/servers`, `/server <uuid>` | Deployed servers, five per page, and one server's screen |
| `/status` | Every server the status service knows: online mark, latency, host label, the Redis byte counters |
| `/regions`, `/region <uuid>` | Regions, five per page, and one region's screen |
| `/data_report` | Traffic of all servers for 1h, 3h, 12h, 24h, 3d, 7d or 30d, from ClickHouse |
| `/user <uuid or e-mail>`, `/top_users` | One account; the 15 accounts with the most traffic in their current period |
| `/thread_id` | The id of the forum thread it is sent in, for `TELEGRAM_HERALD_THREAD` |
| `/voucher_batch <product> <count> <reseller>`, `/voucher_stats` | Make a batch of voucher keys (sent as a file) and count the batches; see [`VOUCHERS.md`](VOUCHERS.md) |
| `/partner_stats [YYYY-MM]` | Per partner campaign: code entries, paying accounts, sales, refunds, net revenue, the partner's share, what is payable and the wallet the partner set; the last full month by default; see [`PARTNERS.md`](PARTNERS.md) |
| `/partner_invite <campaign>` | A one-time customer bot link, valid 7 days, that binds the campaign to the Telegram account that opens it; see [`PARTNERS.md`](PARTNERS.md), "Binding" |
| `/payouts` | The partners' open payout requests, oldest first, with the day each is due; overdue ones are flagged, and so are requests whose sales look self-dealt (`CHECK first_payments_burst`, `CHECK shared_store_purchase`; see [`PARTNERS.md`](PARTNERS.md), "Self-dealing") |
| `/payout_paid <request id> <tx hash>` | Marks an open payout request paid by that Polygon transaction (`0x...`); the partner is told in the customer bot |
| `/payout_reject <request id> <reason>` | Marks an open payout request rejected; the partner is told, with the reason |

A message forwarded to the bot is searched for a UUID; the bot offers that account's menu.

Menus:

- Region screen: Enable or Disable, Servers, Reports (1h to 7d), Top Users, back to the list.
- Region's servers: one button per server to its screen with a Remove button beside it, Add
  Server, back. Add Server lists every deployed server not in the region, of any country,
  bridges included.
- Server screen: Enable or Disable, Health, Reports (1h to 7d), Top Users, back to the list.
- Traffic report: period, then a summary with Servers and Top Users pages.

### Screens

The blocks below are examples of the format, built from the templates in
`src/adapters/telegram/formatters/` and the keyboards in `src/adapters/telegram/keyboards/`.
Server names, ids and numbers are invented. Buttons are shown in square brackets. The bot uses
emoji where these blocks have words in parentheses: `(green)`, `(red)` and `(yellow)` are
coloured circles, `(flag DE)` is the country's flag, `(premium)` a gem, `(up)` and `(down)`
arrows, `(bridge)` a bridge; other emoji are named the same way, such as `(globe)` or `(chart)`.
Bold and code formatting are left out.

`/regions` (`RegionAdminFormatter.format_region_list_header`, `regions_list_keyboard`). A region
button reads: availability mark, flag, country, the length of the region's server list, and the
premium mark.

```
(globe) Regions (1-3 of 3)
━━━━━━━━━━━━━━━━━━━━━━━━━━━

Select a region to view details:

[ (green) (flag DE) DE | 2 srv ]
[ (green) (flag NL) NL | 1 srv (premium) ]
[ (red) (flag FI) FI | 1 srv ]
```

A region's servers (`format_region_servers_page`, `region_servers_keyboard`). The mark is red
when the server is disabled, yellow when it is enabled and the status service reports it
offline, green otherwise, also when the status service does not know it.

```
(server) Servers in Region (1-2 of 2)
━━━━━━━━━━━━━━━━━━━━━━━━━━━

(green) de-01.example.net
   11111111-1111-4111-8111-111111111111
   Latency: 40ms

(yellow) de-02.example.net
   22222222-2222-4222-8222-222222222222
   Latency: —

[ (server) de-01.exampl... ] [ (cross) Remove ]
[ (server) de-02.exampl... ] [ (cross) Remove ]
[ (plus) Add Server ]
[ << Back to Region ]
```

`/data_report`, period 24h (`TrafficReportFormatter.format_summary`, `summary_keyboard`). Totals
leave out bridges; bridge traffic has its own line when there is any. "Servers" counts the
servers with traffic in the period; "Users" is the length of the top list, at most 50.

```
(chart) Traffic Report - Last 24h
━━━━━━━━━━━━━━━━━━━━━━━━━━━

Total: 300.0 GB
 (up) Up: 20.0 GB
 (down) Down: 280.0 GB

(bridge) Bridge Traffic (not counted): 40.0 GB
 (up) Up: 2.0 GB
 (down) Down: 38.0 GB

(server) Servers: 3 active + 1 bridges
(people) Users: 50 in top

[ (server) Servers ] [ (people) Top Users ]
[ << Period ]
```

## The herald channel

With `TELEGRAM_HERALD_ENABLED`, events are posted to the chat `TELEGRAM_CHANNEL_ID`, in the thread
`TELEGRAM_HERALD_THREAD`, each prefixed with `[<Environment>-<host name of the process>]:`
(`src/adapters/telegram/herald.py`). A failed post is dropped silently.

Server events:

```
[Staging-api-1]:
server discovered:
bridge: False
premium: False
xray_duality
DE
11111111-1111-4111-8111-111111111111
```

and `server destroyed:` with protocol, country, id and `is_bridge`. The channel also gets account
events (sign-ups by e-mail, Telegram and Firebase), payment events, traffic package and limit
changes, suspensions, and alerts raised with `alert()` (`src/adapters/telegram/alert.py`). These
messages carry internal account ids.

## Shown but not kept up to date

- "Live Traffic" on the server and health screens, and the byte counts of `/status`, are not a
  rate or a recent figure: they are the totals since the server's Redis counter was created. The
  counter disappears 7 days after its last update and then starts again from zero.
- The server count of a region ("2 srv", "Servers: 2 assigned") is the length of its list. It
  includes disabled servers, and destroyed ones: the destroy hook does not remove a server from
  its region (`mutate_region` in `src/usecases/api/internal/destroy/usecase.py` tests
  `server.uuid not in region` instead of `region.servers`).
- The bot keeps lists in process memory per chat. The region list is reloaded after an enable or
  disable in the region menu or by sending `/regions` again. A region's server list is reloaded
  only after an add or remove in that region, so a server enabled or disabled from the server
  menu keeps its old mark there until then. The marks are not refreshed by themselves.
- A green mark means "enabled and not reported offline". A server the status service does not
  list, or every server when the service is unreachable for that screen, shows green.
- The pool level is not shown in the bot; only `GET /v1/admin/pool/status` has it.

## Limits

- Without `STATUS_SERVICE`, the server list, the server screen, health and a region's server list
  fail: the status client raises before the screen is built, and `/server <uuid>` gets no answer.
  Enable and disable from those screens are then out of reach in the bot; the admin API works.
- With the status service configured, a server it does not list is not read for traffic.
- Reports and region traffic need ClickHouse. The table `traffic_events` is not created by this
  repository. The ClickHouse client of the bot is created outside the error handling of the
  region traffic query, so when ClickHouse cannot be reached the region screen may not open.
- The user-name whitelist filters messages, not button presses (`create_router` applies
  `router.message.filter` only). In a chat shared with other people, anyone there can press the
  bot's Enable, Disable, Add and Remove buttons.
- `ResetUsageEvent.raise_background` in `src/tasks/vpn_management/reset_user_usage.py` passes
  the account id as the second positional argument of `send_server_event`, which is the chat id:
  the "release watchdog set" event goes to no valid chat and is dropped.
- The node list for the checker is fetched with `DISCOVERY_KEY` in the query string, so the key
  appears in URLs.
