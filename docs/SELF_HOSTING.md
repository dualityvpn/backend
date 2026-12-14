# Running your own backend

What this gives you: the API the apps talk to, with accounts, regions, servers and plans, on one
machine. Payments, the Telegram bots, Firebase sign-in, push notifications, e-mail and Sentry are
separate integrations; all of them are off until you configure them.

State of this guide (4 Dec 2026): the steps under "From the checkout" and "First setup" were run on
a clean checkout, up to a registered server and a user with a plan. The compose file was written
from them and has not been run yet. Handing out a VPN config was not run either: it needs a real
server (see `dualityvpn/node`).

## What you need
- Docker with the compose plugin, or Python 3.11 with [uv](https://docs.astral.sh/uv/).
- A host name with TLS in front of the API before anything outside the machine uses it.
- At least one VPN server built from `dualityvpn/node`.

## Start

```
cp selfhost/settings.example.toml selfhost/settings.toml
# set JWT_SECRET, MANAGEMENT_USER, MANAGEMENT_PASSWORD and DISCOVERY_KEY in it
docker compose -f selfhost/compose.yml up --build
```

The API answers on `http://127.0.0.1:15001`; `/docs` lists every
endpoint.

Before the three processes start, the `geoip-init` container puts the country and ASN databases
listed in `deps/downloads.lock` into the `geoip-data` volume: DB-IP Lite, CC BY 4.0,
[IP Geolocation by DB-IP](https://db-ip.com). It downloads them from GitHub on the first start
only; a later start finds them in the volume with the pinned checksums.

### From the checkout

The application runs from the checkout, without the compose file. MongoDB 7 and Redis 7 run in
Docker here; a local install of each works the same.

```
uv sync --frozen --no-dev --no-install-project
docker run -d -p 127.0.0.1:27017:27017 mongo:7
docker run -d -p 127.0.0.1:6379:6379 redis:7-alpine
cp selfhost/settings.example.toml src/.settings.toml     # host = "127.0.0.1" for both databases
make fetch                                      # and GEOIP_DIR = "geoip" in src/.settings.toml
PYTHONPATH=src uv run --no-sync uvicorn application.web.start:application --port 5001
```

Leave `VAULT_URL` unset: Vault is read only when that variable has a value.

## First setup

The admin API uses HTTP basic auth with `MANAGEMENT_USER` / `MANAGEMENT_PASSWORD`.

1. **A region** for every country you have a server in:
   ```
   curl -u "$ADMIN" -X POST "$API/v1/admin/region" \
        -H 'content-type: application/json' -d '{"country_code": "NL"}'
   ```
2. **A server.** A node registers itself: when it is installed it posts its description to
   `POST /v1/system/discover/xrayduality` with your `DISCOVERY_KEY`. Give the node's installer
   this API's address and the key. The server appears in `GET /v1/admin/server/list` and in its
   country's region. Registration is refused for a country that has no region.
   [`ROUTING.md`](ROUTING.md), "Add a server", has the request body and how its fields match the
   node's files; the same document covers bridges, several servers in one region and taking a
   server out of rotation.
3. **A user** signs up in the app, or with `POST /v1/auth/signUp`.
4. **A plan by hand**, when there is no payment provider:
   ```
   curl -u "$ADMIN" -X POST "$API/v1/admin/user/$USER_ID/plan" \
        -H 'content-type: application/json' -d '{"access_level": "premium", "days": 30}'
   curl -u "$ADMIN" -X DELETE "$API/v1/admin/user/$USER_ID/plan"     # take it back
   ```
   A plan is the subscription tier with an end date and unlimited traffic. Where Adapty is
   connected it stays the source of truth and its next event for the user replaces a hand-given
   plan.

## Your own catalogue

Put your `products.json`, `plans.json` and `paywalls.json` in one directory and name it in
`DUALITY_CONFIG_CATALOG`. The package's example (`python -c "import duality_config;
print(duality_config.example_catalog_path())"`) has the full shape: seven products and their plans
and paywalls with invented store ids and prices; copy it and change it. Each product's
`internalPackageId` must be a package the backend has (`PackageID` in `model/traffic/package.py`),
and every package the backend sells needs a product (`SMALL`, `MEDIUM`, `LARGE` and the three
subscription packages). The paid access levels and their order are the plans of `plans.json` that
are sold, lowest first.

The data comes from the catalogue too (`model/traffic/catalogue.py`): a one-time pack gives its
product's `gbLimit`, a product with unlimited data gives unlimited traffic, and the free plan
(`plans.free`) gives `welcomeGb` once at sign-up and `recurringMb` again every `recurringTtlDays`
days. Stored documents name a package by its code (`model/traffic/package_code.py`): the App Store
id of its product, of the shortest period when a package has several. An App Store id the
catalogue changes no longer reads back from what was stored under the old one.

Each process reads the three documents once when it starts, logs the directory it uses, and does
not start when one is missing (`CatalogNotFound` names the directory and the file), or when the
catalogue lacks a free-plan number or a product for one of the packages (`CatalogueError`).

With Docker the directory has to be inside the containers. Mount it into the three services of
`selfhost/compose.yml` (the `volumes` and `environment` of `x-app`):

```
  environment:
    DUALITY_CONFIG_CATALOG: /catalog
  volumes:
    - ./my-catalog:/catalog:ro
```

Running from the checkout, set the variable in the shell that starts the processes
(`DUALITY_CONFIG_CATALOG=$PWD/my-catalog make web`). Unset or empty means the package's
example catalogue.

## Hosts the apps reach outside the tunnel

`VPN_DIRECT_DOMAINS` (exact hosts, config v3 and the subscription) and `VPN_DIRECT_DOMAIN_SUFFIXES`
(domain suffixes, config v2) name the hosts a client connects to directly, not through the VPN:
normally this API's own hosts, so the app can reach the backend whatever the tunnel does. Each
is a list, or one comma-separated string. Empty by default: no such rule is sent.

## Watching the servers

What the backend knows about each server, and the operator bot and reports that show it, are in
[Operator tools](https://github.com/dualityvpn/backend/wiki/Operator-Tools). Without `STATUS_SERVICE` and ClickHouse the admin API
and the bot's region menus work; the bot's server screens and the traffic reports do not.

## What is not automatic yet
- The four secrets have no default. The API refuses to start while one of them is empty or a
  placeholder, and names it in the error.
- A hand-given plan is not downgraded by a job on the day it ends: the account stops counting as
  paid from that moment, but its traffic package stays unlimited until the plan is taken back.
- The products and prices come from the `duality-config` package. Without
  `DUALITY_CONFIG_CATALOG` you run on the package's example catalogue, whose store ids and prices
  are invented: no store sells its products. `config/catalog/` does not exist
  for you: its files come from the operator's private assets, and `make fetch` copies nothing
  there without them. See "Your own catalogue" below.
