<div align="center">

<img src="https://dualityvpn.io/icon-192.png" width="96" height="96" alt="Duality VPN">

# Duality VPN backend

The HTTP API of Duality VPN: accounts, plans, traffic limits, the list of VPN servers and the
client configuration for them.

[![Licence: AGPL-3.0](https://img.shields.io/badge/licence-AGPL--3.0-blue.svg)](LICENSE)
![Python 3.11](https://img.shields.io/badge/python-3.11-3776AB.svg)
![FastAPI 0.165](https://img.shields.io/badge/fastapi-0.165-009688.svg)
![Platform: Linux, Docker](https://img.shields.io/badge/platform-Linux%20%7C%20Docker-lightgrey.svg)

<sub>The apps that use it</sub><br>
<a href="https://apps.apple.com/app/apple-store/id6752567973?pt=128119500&ct=github-backend&mt=8"><img src="https://tools.applemediaservices.com/api/badges/download-on-the-app-store/black/en-us?size=250x83" alt="Download on the App Store" height="40"></a>
<a href="https://dualityvpn.io/download?utm_source=github&utm_medium=readme&utm_campaign=open-source&utm_content=backend"><img src="https://play.google.com/intl/en_us/badges/static/images/badges/en_badge_web_generic.png" alt="Get it on Google Play" height="60"></a>

[Website](https://dualityvpn.io/?utm_source=github&utm_medium=readme&utm_campaign=open-source&utm_content=backend) ·
[App Store](https://apps.apple.com/app/apple-store/id6752567973?pt=128119500&ct=github-backend&mt=8) ·
[Google Play](https://dualityvpn.io/download?utm_source=github&utm_medium=readme&utm_campaign=open-source&utm_content=backend)

**Backend** ·
[Site](https://github.com/dualityvpn/site) ·
[iOS and macOS](https://github.com/dualityvpn/ios) ·
[Android and Windows](https://github.com/dualityvpn/flutter) ·
[Config](https://github.com/dualityvpn/config) ·
[Node](https://github.com/dualityvpn/node)

</div>

This repository is the server side of the Duality VPN apps, site and Telegram bot, one of the six
repositories linked above that the running service is built from.

## Features

| Area | What is there | Routes and code |
|---|---|---|
| Accounts | Sign-up and login by e-mail and password, Firebase sign-in, Telegram sign-in, one-time login links, token refresh, password reset by a link sent to the e-mail | `/v1/auth/*` |
| Profile | The profile, devices, accepted policies, change of e-mail and password, logout, account deletion | `/v1/profile*` |
| VPN access | Which regions and routes are available, a client configuration for a server, a subscription URL for third-party clients and its rotation | `/v1/vpn/*`, `/v2/vpn/*`, `/v3/vpn/config`, `/v1/sub/{token}`, `/v1/profile/subscription*` |
| Traffic | Traffic packages with a limit and a lifetime, usage read from the servers, the reset of a period, limits shown to the client | `/v1/profile/limits`, `src/model/traffic/`, `src/tasks/vpn_management/` |
| Plans and payments | Adapty webhooks (App Store, Google Play, Stripe), Telegram Stars invoices and refunds; the catalogue's payment methods outside the stores, paid through installed providers and their callbacks ([`docs/PAYMENT_METHODS.md`](docs/PAYMENT_METHODS.md)) | `/v1/payment/*`, `/v2/payment/*`, `/v1/telegram/stars/*`, `/v1/payments/methods/*` |
| Referrals | Referral codes, applying a code, rewards and deferred rewards, promo codes | `/v1/referral/*`, `/v1/admin/promo-code` |
| Voucher keys | One-time activation keys made in batches for resellers and redeemed once for a subscription of the catalogue. See [`docs/VOUCHERS.md`](docs/VOUCHERS.md) | `/v1/voucher/redeem`, `/v1/admin/voucher/*` |
| Partner sales | An account that entered a partner's (a `creator_` campaign's) code within the catalogue's window before its first paid purchase is the partner's; each of its payments is recorded from the Adapty webhook once per transaction, numbered, with the partner's share (full for the first payments, a lower share after); refunds take it back. A report per campaign. A partner is an account: it signs up by itself in the site's partner cabinet (or the customer bot's `/start partner`: a code, a campaign and a share link of its own), or an operator's one-time invite binds a campaign to it; in the cabinet (or the bot) the partner sees the campaign, sales and balance, sets a wallet for USDC on Polygon (PoS) and requests payouts, which operators mark paid or rejected. See [`docs/PARTNERS.md`](docs/PARTNERS.md) | `/v1/partner` (`signup`, `wallet`, `payout`), `/v1/admin/partners/stats`, `/partner_stats`, `/partner_invite`, `/payouts`, `/payout_paid`, `/payout_reject`; customer bot `/start partner`, `/start <code>`, `/partner`, `/partner_wallet`, `/partner_payout`; `src/usecases/api/partner/` |
| One code field | The apps' single "Enter a code" field: a voucher key or a referral / promo code, told apart by its form. See [`docs/VOUCHERS.md`](docs/VOUCHERS.md#one-field-for-every-code) | `/v1/code/redeem`, `src/usecases/api/code/` |
| Servers | A server registers itself with a shared key and is removed the same way; servers are grouped into regions by country | `/v1/system/discover/*` |
| Regions, bridges, load | A client asks for a region and gets every usable server of it, balanced in the client (round robin; least delay through a bridge). A server flagged `is_bridge` becomes the entry hop in front of the exit servers for clients in a country of `VPN_BRIDGE_COUNTRIES`. Free and paid servers, enable and disable, a pool of prepared credentials. See [`docs/ROUTING.md`](docs/ROUTING.md) | `/v3/vpn/config`, `/v1/admin/region*`, `/v1/admin/server*`, `src/usecases/api/vpn/v3/` |
| Server status | Per-server flags, health from an external status service, byte counters per server and account, reports by period. See [`docs/OPERATOR_TOOLS.md`](docs/OPERATOR_TOOLS.md) | `src/application/heartbeat/`, `/v1/admin/pool/status`, `src/adapters/telegram/` |
| Admin API | Regions and servers (list, enable, disable, move), users (find, ban, restore, give or take a plan, add traffic, remove the limit, read and reset usage), the customer bot's registration, voiding a Stars payment | `/v1/admin/*`, HTTP basic auth |
| Telegram | A customer bot with a Mini App and payments in Stars; an operator bot with server, region, user and traffic reports; alerts to an operators' chat | `/v1/telegram/webhook`, `src/adapters/telegram/` |
| Notifications | E-mail, Apple push, Android push, Telegram messages, sent by background tasks | `src/adapters/notifications/`, `src/tasks/notifications/` |
| Clients | Latest and minimum supported app version, feature flags, connection reports | `/v1/client/*` |

`/docs` on a running instance lists every endpoint with its request and response models.

What a client gets as VPN access:

- **Protocol.** Trojan over WebSocket and TLS, served by Xray on the nodes
  (`src/adapters/vpn_server/xrayduality.py`). `/v2/vpn/*` and `/v3/vpn/config` return a complete
  Xray configuration built from typed models (`src/sdk/xtls/`). An adapter for Shadowsocks
  (Outline) servers is in `src/adapters/vpn_server/shadow_socks.py`.
- **Subscription URL.** `/v1/sub/{token}` serves the same servers to third-party clients, as a
  base64 list of `trojan://` links or as an array of Xray JSON configurations
  ([`docs/TELEGRAM.md`](docs/TELEGRAM.md), "Subscription URL").
- **Routing.** The servers of the region sit behind an Xray balancer in the configuration; see
  [`docs/ROUTING.md`](docs/ROUTING.md).
  Hosts named in `VPN_DIRECT_DOMAINS` and `VPN_DIRECT_DOMAIN_SUFFIXES` are routed outside the
  tunnel.
- **Kill switch.** Not a function of the backend; see the app repositories.

Products, prices and plans are not written in this code. They come from the
[`duality-config`](https://github.com/dualityvpn/config) package, or from the directory in
`DUALITY_CONFIG_CATALOG` (see [Configuration](#configuration)).

## Architecture

Three processes from one code base, plus MongoDB and Redis. `docker/entrypoint.sh` starts one of
them by the `APP_ROLE` the image sets.

| Process | Entry point | Job |
|---|---|---|
| web | `src/application/web` (`uvicorn application.web.start:application`) | The FastAPI application |
| tasks | `src/application/background` (`arq application.background.bootstrap.WorkerSettings`) | An [arq](https://arq-docs.helpmanual.io) worker for mail, push, Telegram messages and work on the VPN servers |
| heartbeat | `src/application/heartbeat` (`python -m application.heartbeat.start`) | The periodic jobs: reading traffic from the servers, resetting periods, keeping the pool of prepared accesses filled, sweeping Stars payments; it also runs the operator bot when that is enabled |

MongoDB holds the documents (accounts, sessions, accesses, regions, servers, payments, referrals).
Redis holds the arq queue, locks, rate-limit counters, one-time tokens and the per-user traffic
counters. The web application creates the MongoDB indexes it needs when it starts
(`src/application/setup/indexes.py`); there is no migration step.

```
src/
  application/   the three entry points
  usecases/      one use case per operation: a request model, a response model, execute()
  model/         domain models (account, traffic, vpn, payments, referral)
  adapters/      other services: Adapty, Stripe, Telegram, mail and push, VPN servers
  interfaces/    operations on a user's traffic and on VPN accesses shared by use cases
  tasks/         background task definitions
  sdk/           what the layers above share: storage, security, web helpers, geolocation
  settings.py    every setting and its default
test/            the test suite; test/fakes holds the stand-ins the tests share
```

The rules the code follows ([`docs/CODESTYLE.md`](docs/CODESTYLE.md)):

- An endpoint (`src/application/web/endpoints/`) builds a request model, calls one use case and
  returns its response. It holds no logic of its own.
- A use case (`src/usecases/api/`) has a typed request, a typed response and an async
  `__execute__`. It raises `ApplicationError`; it does not return error dictionaries.
- A use case reads and writes through the storage shortcuts and the query builder
  (`src/usecases/storage/`, `src/sdk/repository/mongo/`), not through raw database calls.
- A client of another service (`src/adapters/**/client.py`) takes its configuration from the
  caller and does asynchronous I/O with a reused `httpx.AsyncClient`.

Optional integrations, each off until it is configured: Adapty, Stripe, payment method providers, Firebase,
the Telegram bots, Apple and Android push, e-mail, ClickHouse for traffic statistics, Sentry,
Elastic APM, HashiCorp Vault for secrets.

## Run

[`docs/SELF_HOSTING.md`](docs/SELF_HOSTING.md) is the guide: the compose file, the four secrets
that have no default, and the first setup (a region, a server, a user, a plan given by hand). It
also records which of its steps have been run on a clean checkout and which have not.

```
cp settings.example.toml settings.toml
# set JWT_SECRET, MANAGEMENT_USER, MANAGEMENT_PASSWORD and DISCOVERY_KEY in it
docker compose -f docker-compose.selfhost.yml up --build
```

The API answers on `http://127.0.0.1:15001`. The compose file starts the three processes,
MongoDB 7 and Redis 7, and mounts `settings.toml` as `src/.settings.toml`. Put a TLS reverse proxy
in front before anything outside the machine uses it.

From the checkout, without the compose file, with Python 3.11 and [uv](https://docs.astral.sh/uv/). MongoDB 7 and Redis 7
run in Docker here; a local install of each works the same:

```
uv sync --frozen --no-dev --no-install-project
docker run -d -p 127.0.0.1:27017:27017 mongo:7
docker run -d -p 127.0.0.1:6379:6379 redis:7-alpine
cp settings.example.toml src/.settings.toml     # host = "127.0.0.1" for both databases
make fetch                                      # and GEOIP_DIR = "geoip" in src/.settings.toml
PYTHONPATH=src uv run --no-sync uvicorn application.web.start:application --port 5001
```

What is not in the repository:

| Input | How it is supplied |
|---|---|
| The four secrets | `settings.toml` (or Vault). The web application refuses to start while one is empty or a placeholder, and names it in the error (`src/application/setup/secrets.py`) |
| `duality-config` | A dependency pinned by git tag in `pyproject.toml`. The repository is public: `uv sync` and the image builds fetch it without a token |
| Country and ASN databases | Downloaded, see [What a build downloads](#what-a-build-downloads). Without them location detection is off and requests are treated as coming from an unknown country |
| A VPN server | Built from [`dualityvpn/node`](https://github.com/dualityvpn/node); it registers itself at `POST /v1/system/discover/xrayduality` with `DISCOVERY_KEY` |
| Credentials of the optional integrations | Settings, see below |

`docker-compose.yml` and `config/nginx.conf` are the layout of a larger deployment: four web
containers and two task workers behind nginx, with MongoDB, Redis and Vault outside the file.
nginx takes the client address from `X-Forwarded-For` when the request comes from Docker's
default networks or from the networks in `TRUSTED_PROXY_CIDRS` (space-separated CIDRs of the
reverse proxies in front, a build argument read from the shell or `.env`).

## What a build downloads

`scripts/fetch.sh` is a copy of `fetch/fetch.sh` in [dualityvpn/config](https://github.com/dualityvpn/config#fetchsh), the same in every repository that has it: edit it there and copy it here. The workflow `fetch.sh` fails when the two differ.

[`downloads.lock`](downloads.lock) is the list: every file this repository takes from outside it,
each public file pinned by SHA-256. `scripts/fetch.sh` (`make fetch`) puts them in place,
downloads a file only when it is not already there with that checksum, and refuses a download
with another checksum. `FETCH_ONLY=files`, `FETCH_ONLY=assets` or `FETCH_ONLY=providers` limits a run to one kind.

| What | Where it goes | Source | Licence |
|---|---|---|---|
| Country and ASN databases (`dbip-country-lite.mmdb`, `dbip-asn-lite.mmdb`) | `/opt/geoip` in the `geoip-data` volume, written by the `geoip-init` container before the web containers start; `./geoip` with `make fetch` | DB-IP Lite, December 2026, as release `geoip-2026-12` of [dualityvpn/artifacts](https://github.com/dualityvpn/artifacts). [IP Geolocation by DB-IP](https://db-ip.com) | CC BY 4.0 |
| Product catalogue (`products.json`, `plans.json`, `paywalls.json`) | `config/catalog/`, written by the deploy before the images are built and copied to `/code/config/catalog` in the image | The operator's private assets repository, at the tag in `downloads.lock`. Not available to a clone | Not part of this repository's licence |
| Payment providers (a Python package) | `providers/package`, written by the deploy before the images are built and installed into the image | The operator's private payment providers, at the tag in `downloads.lock`, with `PROVIDERS_REPO_URL`. Not available to a clone: every payment method is then shown as unavailable | Not part of this repository's licence |

The application reads the databases from `GEOIP_DIR` (default `/opt/geoip`; a relative path is
taken from the repository root).

A clone has no access to the private assets: `scripts/fetch.sh` says so, copies nothing to
`config/catalog/`, and the service runs on the example catalogue of the `duality-config` package,
whose store ids and prices are invented (see `DUALITY_CONFIG_CATALOG` under Configuration). The
deploy runs the script with `--require-real` and stops when the private assets cannot be read.

## Tests

```
make install    # uv sync --frozen
make test       # uv run --no-sync pytest test
```

`make` lists the other targets: the three processes run locally (`web`, `worker`, `heartbeat`),
the self-hosted stack (`up`, `down`) and the dependency audit CI runs (`audit`).

The suite needs no network. Tests that need a Redis server are skipped when there is none; the
node integration tests are skipped without the xray binary and a node gateway
(`test/vpn/node_harness.py`). `.github/workflows/tests.yml` runs the same command on every push
and pull request, then `pip-audit` over the locked dependencies.

The suite runs on the example catalogue of `duality-config` (`test/conftest.py`); tests take product
ids, prices and Stars prices from it through `test/fakes/catalog.py`, never as literals. To run it
against another catalogue, name its directory: `DUALITY_CONFIG_CATALOG=config/catalog make test`.

## Configuration

A setting is read once, when a process starts, from three places in this order; a later one
replaces an earlier one (`src/sdk/settings/settings.py`):

1. the default in `src/settings.py`;
2. HashiCorp Vault, only when `VAULT_URL` is set: the KV path
   `<NAMESPACE>/data/<ENVIRONMENT>/<SERVICE_NAME>`, read with `VAULT_TOKEN`;
3. `src/.settings.toml`, when the file exists.

Environment variables:

| Variable | What it is |
|---|---|
| `VAULT_URL`, `VAULT_TOKEN` | Address and token of Vault. Leave `VAULT_URL` unset or empty to run without Vault |
| `ENVIRONMENT` | The environment segment of the Vault path |
| `APP_ROLE` | `web_app`, `task_app` or `heartbeat`: the process `docker/entrypoint.sh` starts. Set by `docker/app.Dockerfile` from a build argument |
| `DUALITY_CONFIG_CATALOG` | The directory of the product catalogue (`products.json`, `plans.json`, `paywalls.json`), read by `duality-config` only. Unset or empty: the package's example catalogue, whose store ids and prices are invented. When set, every process reads the three documents once at start and does not start if one is missing (`CatalogNotFound`). `docker-compose.yml` passes it from `.env`; the deploy sets `/code/config/catalog` |
| `APP_VERSION` | The release name sent to Sentry |

Groups of settings (`src/settings.py` has every key and its default;
[`settings.example.toml`](settings.example.toml) has the ones a self-hosted copy must set):

| Group | Keys | What they do |
|---|---|---|
| Required secrets | `JWT_SECRET`, `MANAGEMENT_USER`, `MANAGEMENT_PASSWORD`, `DISCOVERY_KEY` | Sign the tokens; the admin API's basic auth pair; the key a server presents when it registers. No default |
| Service | `APP_DOMAIN`, `CONFIRMATION_BASE_URL`, `PRODUCT_NAME`, `DEBUG`, `HOST`, `PORT` | Public host names used in links, the display name, log verbosity |
| Storage | `MONGO_DATABASE`, `REDIS_DATABASE`, `CLICKHOUSE_DATABASE` | Connection tables |
| Sign-up | `SIGNUP_ENABLED`, `SIGNUP_CHALLENGE_ENABLED`, `FIREBASE_SETTINGS` | The e-mail sign-up form, the e-mail confirmation challenge, the Firebase service account |
| Traffic | `TRAFFIC_MONITOR_ENABLED`, `TRAFFIC_CONTROL_ENABLED`, `TRAFFIC_LOG_ENABLED`, `TRAFFIC_MONITOR_HEARTBEAT`, `TRAFFIC_DEFAULT_LIMIT_ENABLED` | Reading usage from the servers, enforcing limits, the free-tier cap, and the optional ClickHouse log. The log holds only byte counts: bytes sent and received per account and server; no destinations, no addresses |
| Access pool | `ACCESS_POOL_*` | Accesses prepared on the servers ahead of a connect |
| Direct hosts | `VPN_DIRECT_DOMAINS`, `VPN_DIRECT_DOMAIN_SUFFIXES` | Hosts a client reaches outside the tunnel. Empty: no such rule is sent |
| Rate limits | `RATE_LIMIT_ENABLED`, `RATE_LIMIT_AUTH_*`, `RATE_LIMIT_REFRESH_*`, `RATE_LIMIT_ADMIN_*`, `RATE_LIMIT_SUBSCRIPTION_*`, `RATE_LIMIT_VOUCHER_REDEEM_*` | Requests per window. The subscription and voucher limits are always on; the others only when `RATE_LIMIT_ENABLED` is true |
| Subscription URL | `SUBSCRIPTION_*` | Base URL, refresh interval, how many credentials one request may issue |
| Payments | `ADAPTY`, `ADAPTY_SECRET_KEY`, `ADAPTY_PROFILE_SYNC_ENABLED`, `STRIPE_SECRET_KEY`, `PAYMENT_METHODS` | The basic auth pair Adapty's webhooks must carry (unset: every webhook is refused), the Adapty server API key; the payment methods bound to installed providers with their settings (unset: none can be paid with, [`docs/PAYMENT_METHODS.md`](docs/PAYMENT_METHODS.md)) |
| Customer bot | `TELEGRAM_CUSTOMER_BOT_*`, `TELEGRAM_WEBHOOK_*`, `TELEGRAM_MINI_APP_URL`, `TELEGRAM_SITE_URL`, `TELEGRAM_SUPPORT_EMAIL`, `TELEGRAM_INIT_DATA_MAX_AGE` | See [`docs/TELEGRAM.md`](docs/TELEGRAM.md), "Settings" |
| Operator bots | `TELEGRAM_HERALD_*`, `TELEGRAM_OFFICER_ENABLED`, `TELEGRAM_CHANNEL_ID`, `TELEGRAM_SUPER_USERS` | Alerts to an operators' chat and the operator bot |
| Notifications | `MAILERSEND_API_KEY`, `EMAIL_SENDER`, `APNS` | The mail provider's API key; the address e-mails are sent from; the Apple push key, key id, team id and topic |
| Universal links | `APNS` (`team_id`, `topic`) | The app named by `/.well-known/apple-app-site-association` is the one the push settings name; the list is empty while they are not set |
| Server health | `STATUS_SERVICE` | Basic auth pair of an external status service. Unset: every deployed server is polled |
| Observability | `SENTRY_DSN`, `IS_SENTRY_LOGGING_ENABLED`, `IS_SENTRY_TRACING_ENABLED`, `ENABLE_APM`, `ELASTIC_APM`, `LOGSTASH` | Error reporting and tracing |

## Built on

| Component | What it does here | Upstream | Licence |
|---|---|---|---|
| FastAPI | The web application, routing, OpenAPI at `/docs` | [fastapi/fastapi](https://github.com/fastapi/fastapi) | MIT |
| Starlette | The ASGI layer under FastAPI; the access-log middleware | [encode/starlette](https://github.com/encode/starlette) | BSD-3-Clause |
| Pydantic, pydantic-extra-types | Request, response and domain models; country codes | [pydantic/pydantic](https://github.com/pydantic/pydantic), [pydantic/pydantic-extra-types](https://github.com/pydantic/pydantic-extra-types) | MIT |
| Uvicorn | The ASGI server of the web process | [encode/uvicorn](https://github.com/encode/uvicorn) | BSD-3-Clause |
| uvloop | The event loop | [MagicStack/uvloop](https://github.com/MagicStack/uvloop) | MIT or Apache-2.0 |
| Motor, PyMongo | The asynchronous MongoDB driver | [mongodb/motor](https://github.com/mongodb/motor), [mongodb/mongo-python-driver](https://github.com/mongodb/mongo-python-driver) | Apache-2.0 |
| redis-py, hiredis | The Redis client and its parser | [redis/redis-py](https://github.com/redis/redis-py), [redis/hiredis-py](https://github.com/redis/hiredis-py) | MIT, BSD |
| arq | The task queue of the tasks process | [python-arq/arq](https://github.com/python-arq/arq) | MIT |
| HTTPX | Every outgoing HTTP call: VPN nodes, Adapty, the Telegram Bot API, Vault, payment method providers | [encode/httpx](https://github.com/encode/httpx) | BSD-3-Clause |
| PyJWT | Signing and verifying access and refresh tokens | [jpadilla/pyjwt](https://github.com/jpadilla/pyjwt) | MIT |
| bcrypt | Password hashing | [pyca/bcrypt](https://github.com/pyca/bcrypt) | Apache-2.0 |
| email-validator | Checking the format of an e-mail address | [JoshData/python-email-validator](https://github.com/JoshData/python-email-validator) | Unlicense |
| aiogram | The operator bots | [aiogram/aiogram](https://github.com/aiogram/aiogram) | MIT |
| firebase-admin | Verifying Firebase sign-in tokens; Android push through Firebase Cloud Messaging | [firebase/firebase-admin-python](https://github.com/firebase/firebase-admin-python) | Apache-2.0 |
| aioapns | Apple push | [Fatal1ty/aioapns](https://github.com/Fatal1ty/aioapns) | Apache-2.0 |
| pystmark | Sending e-mail through the Postmark API | [xsleonard/pystmark](https://github.com/xsleonard/pystmark) | MIT |
| Jinja2 | The e-mail and password confirmation pages | [pallets/jinja](https://github.com/pallets/jinja) | BSD-3-Clause |
| geoip2 | Reading the country and ASN databases | [maxmind/GeoIP2-python](https://github.com/maxmind/GeoIP2-python) | Apache-2.0 |
| DB-IP Lite Country and ASN | Country and network of a request's address. [IP Geolocation by DB-IP](https://db-ip.com) | [db-ip.com](https://db-ip.com), kept as release `geoip-2026-12` of [dualityvpn/artifacts](https://github.com/dualityvpn/artifacts) | CC BY 4.0 |
| clickhouse-connect | The optional traffic log | [ClickHouse/clickhouse-connect](https://github.com/ClickHouse/clickhouse-connect) | Apache-2.0 |
| sentry-sdk | Optional error reporting | [getsentry/sentry-python](https://github.com/getsentry/sentry-python) | MIT |
| elastic-apm | Optional tracing; the trace id in responses | [elastic/apm-agent-python](https://github.com/elastic/apm-agent-python) | BSD-3-Clause |
| msgpack, ujson | Serialisation of stored and cached values | [msgpack/msgpack-python](https://github.com/msgpack/msgpack-python), [ultrajson/ultrajson](https://github.com/ultrajson/ultrajson) | Apache-2.0; BSD-3-Clause and TCL |
| pytz | Time zones | [stub42/pytz](https://github.com/stub42/pytz) | MIT |
| pycountry | Country data behind the country-code type | [pycountry/pycountry](https://github.com/pycountry/pycountry) | LGPL-2.1-only |
| duality-config | Products, prices and plans | [dualityvpn/config](https://github.com/dualityvpn/config) | GPL-3.0-only |
| uv | Dependency resolution and the virtual environment | [astral-sh/uv](https://github.com/astral-sh/uv) | MIT or Apache-2.0 |
| pytest, pytest-asyncio | The test suite | [pytest-dev/pytest](https://github.com/pytest-dev/pytest), [pytest-dev/pytest-asyncio](https://github.com/pytest-dev/pytest-asyncio) | MIT, Apache-2.0 |
| MongoDB, Redis | The two data stores, run as separate services | [mongodb/mongo](https://github.com/mongodb/mongo), [redis/redis](https://github.com/redis/redis) | See upstream |
| Xray-core | Runs on the nodes, not here; this code generates its configuration | [XTLS/Xray-core](https://github.com/XTLS/Xray-core) | MPL-2.0 |

The licences of the Python packages are the ones their installed metadata declares for the
versions in `uv.lock`.

## Privacy and security facts

What is stored about a user:

| Where | What |
|---|---|
| MongoDB `users` (`src/model/account/account.py`) | Account id, e-mail address, bcrypt hash of the password, Firebase uid, Telegram user id, the language Telegram reported, the first start parameter the account entered with, first and last name fields, the join date, active, suspended and e-mail-confirmed flags, the three accepted policies, the plan with its end date, the subscription URL token, and a list of devices (a device id and its platform, Apple or Google) |
| MongoDB `sessions` (`src/model/account/session.py`) | One document per login: the account id, a fingerprint string the client sends, the scopes, the time of the last token refresh |
| MongoDB `access` (`src/model/vpn/access.py`) | The credentials issued to the account on each server |
| MongoDB `telegram_stars_payments`, `external_payments` (`src/model/payments/`) | Stars: the Telegram charge id, Telegram user id, product, amount, invoice payload, status. Payment methods: method, the provider's payment id, account, product, amount, currency, status, refunded amount |
| MongoDB referral collections (`src/model/referral/`) | Referral codes, who referred whom, rewards |
| Redis (`src/model/cache/user.py`) | Per account: bytes sent and received in the current period, the last update, the last and next reset |
| ClickHouse, only when `TRAFFIC_LOG_ENABLED` | Rows of server id, account id, bytes up, bytes down (`src/application/heartbeat/bootstrap.py`) |

What the backend learns from the VPN servers is byte counters per account
(`src/model/vpn/usage.py`). No model has a field for the destinations of a user's traffic, and no
model stores the address a client connects from.

Passwords and tokens:

- Passwords are hashed with bcrypt, cost 12 (`UserAccount.hash_password`). A password is 8
  characters to 72 bytes long.
- Access and refresh tokens are JWTs signed with HS256 and `JWT_SECRET`
  (`src/usecases/api/auth/base.py`, `src/sdk/security/oauth.py`). An access token carries the
  account id and scopes and expires after 12 hours. A refresh token carries a session id and
  expires after 30 days; each refresh replaces the session id, so a refresh token works once.
- The admin API uses one HTTP basic auth pair. A server registers with one shared key.
- The subscription URL token is 256 random bits and is the only credential of `/v1/sub/{token}`.
  Rotating it revokes the credentials already handed out.
- Account deletion (`DELETE /v1/profile`) deactivates the document: it sets it inactive, clears
  the Firebase uid and the subscription token, ends the sessions and marks the accesses inactive.
  The document, with its e-mail address and Telegram id, stays in the database.

What is logged:

- No log line holds an e-mail address, a client address, a network name, a Telegram id, a
  device token, a credential or a request body. `test/sdk/test_log_privacy.py` checks every
  logging call in `src/` against that list.
- The access log line holds the method, path, status and duration, not the client address
  (`src/sdk/web/middleware.py`). The nginx of the compose file writes no request log
  (`config/nginx.conf`). The secret segment of `/v1/sub/`, `/email/confirm/` and
  `/password/confirm/` paths is replaced with `***`.
- `/v3/vpn/config` and `/v1/client/connection/touch` log the country of the request and the
  platform, without the account id.
- Account, payment and server events are logged with the internal account id (a UUID).
- The subscription endpoint remembers in Redis for 30 days that an account's subscription was
  given the bridge chain ([`docs/TELEGRAM.md`](docs/TELEGRAM.md)).
- Logs go to the console and to `var/log/errors.log`. With `SENTRY_DSN` set, records at ERROR
  become Sentry events; `send_default_pii` is off, a denylist scrubs e-mail, token, password and
  device fields, and tokens in URL paths are rewritten (`src/application/setup/logging.py`,
  `sentry_scrub.py`).

Which other services receive data, each only when it is configured:

| Service | What is sent |
|---|---|
| Adapty | The account id as the customer id; for Stars purchases, vouchers and payments with a payment method the transaction, product and price. Adapty sends purchase events back by webhook |
| A payment method's provider | What its provider package sends at checkout: the order's amount and currency, our payment reference, the buyer (account id, e-mail, Telegram id) as the provider needs it ([`docs/PAYMENT_METHODS.md`](docs/PAYMENT_METHODS.md)) |
| Stripe | Nothing from this code: `src/adapters/stripe` reads product ids and prices from the catalogue. Stripe purchases arrive through Adapty |
| Telegram Bot API | Messages to the user's Telegram id, invoices, and, with the herald enabled, operator alerts that carry account ids |
| Firebase | The ID token to verify at sign-in; push messages to Android device tokens |
| Apple Push Notification service | Push messages to Apple device tokens |
| Postmark | The recipient's e-mail address and the message |
| Sentry, Elastic APM, Logstash | Errors and traces, as above |
| GitHub | The download of the country and ASN databases (`downloads.lock`) when the `geoip-init` container starts and the volume does not hold them yet. Lookups are local; no request address is sent to a geolocation service |

Known weaknesses, stated as they are in the code:

- Rate limiting of login, refresh and admin requests is off by default (`RATE_LIMIT_ENABLED`).
- CORS allows every origin (`src/application/web/prepare.py`).
- The request that reads settings from Vault does not verify the TLS certificate
  (`src/sdk/settings/settings.py`).
- The sender address of outgoing mail is a constant in
  `src/adapters/notifications/email_adapter.py`, not a setting.
- A plan given by hand is not downgraded by a job on the day it ends
  ([`docs/SELF_HOSTING.md`](docs/SELF_HOSTING.md)).
- The repository has no `SECURITY.md` and no audit report.

## Documentation

- [`docs/SELF_HOSTING.md`](docs/SELF_HOSTING.md): running your own backend.
- [`docs/ROUTING.md`](docs/ROUTING.md): regions, servers, bridges, how load is spread, the access
  pool, and the operator's steps to add a server or take one out of rotation.
- [`docs/OPERATOR_TOOLS.md`](docs/OPERATOR_TOOLS.md): the status kept per server and region, the
  admin API, the operator bot and the herald channel.
- [`docs/VOUCHERS.md`](docs/VOUCHERS.md): voucher keys for resellers, their redemption, and what
  is still needed to give the subscription through Adapty.
- [`docs/PARTNERS.md`](docs/PARTNERS.md): partners' (promo campaigns') sales, how an account is
  attributed, how payments are recorded from Adapty with the partner's share, the report, and the
  partner cabinet (site and customer bot): signup, binding, wallet, balance and payout requests.
- [`docs/TELEGRAM.md`](docs/TELEGRAM.md): the customer bot, the Mini App, Telegram Stars, the
  subscription URL.
- [`docs/CODESTYLE.md`](docs/CODESTYLE.md): how the code is written.

## Licence

[AGPL-3.0](LICENSE). If you run a modified copy of this backend as a service, the licence requires
you to offer its source to the users of that service.

A commercial licence without that condition is available: write through the
[contact form](https://dualityvpn.io/contact-us?utm_source=github&utm_medium=readme&utm_campaign=open-source&utm_content=backend) of the site.

The licence covers the code. The Duality VPN name and logo are not licensed under it.
