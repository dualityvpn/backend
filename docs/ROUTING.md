# Regions, servers, bridges and load distribution

How the backend decides which VPN servers a client gets, how a connection can enter through one
server and leave through another, and how connections are spread over the servers of a country.
Everything here is read from the code of this repository; file names are given so that each
statement can be checked. The server status, the operator bot and the reports are in
[Operator tools](https://github.com/dualityvpn/backend/wiki/Operator-Tools).

In short:

- Servers are grouped into **regions**, one region per country. A client asks for a region, not
  for a server.
- The backend does not pick one server. It puts **every usable server of the region** into the
  client configuration, and the client's Xray core spreads connections over them with a
  **balancer**: `roundrobin` without a bridge, `leastPing` with one.
- A **bridge** is a server flagged `is_bridge`. For a bridged request the configuration chains each exit server behind the bridges, **on the client side**: the client
  opens the connection to the exit server through a connection to the bridge. There is no tunnel
  between servers and no bridge-specific setup on the node.
- Which requests are bridged is a setting, `VPN_BRIDGE_COUNTRIES` (see "Bridges").
- `/v4/vpn/config` serves the same configuration with a browser-like TLS handshake (see "TLS
  client fingerprint").
- Credentials are issued per account and per server. A **pool** of credentials prepared ahead of
  time can make the first connect faster.

## Terms

| Term | What it is in the code | Model |
|---|---|---|
| Server | One VPN node: its address, host name, WebSocket path, gateway API path and password, country, and four flags | `VPNServer`, `src/model/vpn/server.py`, MongoDB collection `servers` |
| Region | A country code, two flags and an ordered list of server ids | `VPNRegion`, `src/model/vpn/region.py`, collection `regions` |
| Access | One account's credentials on one server: a random id and password created on the node, plus the host name, port and path the client needs | `VPNAUserAccess`, `src/model/vpn/access.py`, collection `access` |
| Bridge | A server with `is_bridge: true`. It is never an exit of a region; it is the first hop for bridged clients | `VPNServer.is_bridge` |
| Egress (exit) server | A server with `is_bridge: false` listed in a region | |

The flags of a server:

| Flag | Default | Effect |
|---|---|---|
| `is_deployed` | `false`; set to `true` by registration | Only deployed servers are used, listed by the admin API, polled and given a pool |
| `is_available` | `false` | Only available servers are put into client configurations. Set by the admin API (enable, disable) or sent at registration |
| `is_premium` | `false` | A free account gets only non-premium servers. A paid account gets both, premium ones first |
| `is_bridge` | `false` | See "Bridges" |

The flags of a region: `is_available` (set to `true` at creation; enable and disable in the
admin API) and `is_premium` (set at creation). A region whose server list is empty is not shown
to clients.

## The path of a connection

The protocol on every hop is Trojan over WebSocket and TLS, to port 443 of the server's host
name (`create_outbound_xray` in `src/usecases/api/vpn/v3/get_config/usecase.py`; the node side is
described in [dualityvpn/node](https://github.com/dualityvpn/node)).

Without a bridge, for a region with two exit servers (`de-01`, `de-02` are example names):

```
 app (Xray core)
   main_balancer, strategy roundrobin, selector "straight_de_"
     straight_de_<tag> ──Trojan/WS/TLS──▶ de-01 ──▶ internet
     straight_de_<tag> ──Trojan/WS/TLS──▶ de-02 ──▶ internet
```

With a bridge (`br-01`), the same region:

```
 app (Xray core)
   main_balancer, strategy leastPing, selector "proxied_de_"
     proxied_de_<tag> ─┐ proxySettings: bridge_de_<tag>, transportLayer
                       ▼
     bridge_de_<tag> ──Trojan/WS/TLS──▶ br-01 ──TCP──▶ de-01 ──▶ internet
                       └──────── TLS from the app to de-01, inside ────────┘
```

What happens in the second case: the outbound for `de-01` carries
`proxySettings: {"tag": "bridge_de_<tag>", "transportLayer": true}`. Xray then opens the TLS
connection to `de-01` through the bridge outbound, so the bridge sees a Trojan request for the
host name of `de-01` and forwards the bytes to it, as it would for any other destination. The
TLS session to `de-01` runs from the app to `de-01`; the bridge does not hold its keys. The node
needs nothing special to act as a bridge: its Xray sends every destination that is not a
private, loopback or multicast address out directly (node `deploy/xray/config.json`).

The bridge only knows the account by the credentials it issued for it. Traffic through a bridge
is read like on any server, written to the traffic log, and not counted against the account's
limit (`TrafficHeartBeat.process` in `src/application/heartbeat/bootstrap.py`: `event.is_bridge`).

## What the client receives

`POST /v3/vpn/config` (and `POST /v4/vpn/config` and the deprecated `POST /v2/vpn/config`, which
run the same use case)
with a region id returns a complete Xray configuration (`VPNGetVPNConfigV3UseCase`):

1. The account is checked as for any connect: active, policies accepted, not suspended for
   traffic. The region must exist and be available.
2. The servers of the region are read with `get_servers`: listed in the region, `is_available`,
   `is_deployed`, not a bridge, and not premium unless the account has a paid plan. None left:
   `404 No available servers for <country>`.
3. When the request is bridged (next section), the bridges are read with `get_bridge_servers`:
   `is_bridge`, available, deployed, and `is_premium` equal to the account's plan.
4. For every one of these servers, and every bridge, the account's access is found or created
   (see "Accesses and the pool"). A server where that fails is left out; when no exit server is
   left the answer is `503`.
5. The configuration is built (`create_xray_config_multi_region`):

| Case | Outbounds | Balancer `main_balancer` |
|---|---|---|
| No bridge | One `straight_<cc>_<tag>` per exit server | `roundrobin` over `straight_<cc>_`, falls back to `blackhole` |
| Bridged | One `bridge_<cc>_<tag>` per bridge; one `proxied_<cc>_<tag>` per pair of exit server and bridge; no direct outbound | `leastPing` over `proxied_<cc>_`, falls back to `blackhole` |

   Every configuration also has a `direct_out` (freedom) and a `blackhole` outbound, and an
   observatory that probes the balanced outbounds every 2 minutes (`probeURL`
   `https://www.google.com/generate_204`). A balancer with no working outbound sends traffic to
   `blackhole`, never outside the tunnel (`tests/vpn/test_get_config_fallback.py`).

6. Every outbound the client dials itself carries the server's IPv4 address next to its host
   name, as `ip_address` in its server entry: the exit server's in a `straight_<cc>_` outbound,
   the bridge's in a `bridge_<cc>_` outbound. A `proxied_<cc>_` outbound has none: the bridge
   reaches the exit server, the client never dials it. `address`, the TLS `serverName` and the
   WebSocket host stay the host name (`tests/vpn/test_get_config_server_ip.py`):

   ```json
   {"address": "de-01.example.com", "port": 443, "password": "<password>",
    "email": "<credential id>", "ip_address": "203.0.113.10"}
   ```

   It is for a client that must not resolve the server's name: the Apple app with the kill
   switch on, where the system drops the tunnel process's own DNS queries. A client that does not
   know the key ignores it, and so does Xray, which reads only its own keys. The address comes
   from the server record (`VPNServer.server.address`), so it follows the server when it
   changes. The subscription's Xray JSON format, built by the same builder, leaves it out
   (`RegionConfig.server_ip_addresses` is empty there); `trojan://` links do not change.

   From `/v4/vpn/config` the TLS settings of every Trojan outbound carry a uTLS `fingerprint`
   (see "TLS client fingerprint"); from `/v3` and `/v2` none.

6. Routing rules, first match wins: the hosts of `VPN_DIRECT_DOMAINS` to `direct_out`;
   BitTorrent to `blackhole`; the per-country rules the client asked for (next paragraph); then
   everything else to `main_balancer`.

Per-country routing. The request may carry `routing`: a `mode` (`inclusive` or `exclusive`) and a
map from a source country to a target country or `direct_out`. For each target country other
than the region's own, the servers of that country are added with their own balancer
`balancer_<cc>_main`, chained through the same bridges when the request is bridged. Traffic to
the source country's addresses (`geoip:<cc>`, plus `geosite:category-<cc>` for `GEOSITE_COUNTRIES`)
goes to that balancer or to `direct_out`. In `exclusive` mode everything that matches no rule
goes to `direct_out`. The pairs a client may ask for are listed by `GET /v2/vpn/availableRoutes`
(`src/usecases/api/vpn/v2/routing/get.py`): any country that has an available region with an
available exit server, as a target; those countries plus the countries the geosite file has a category of
(`GEOSITE_COUNTRIES`) and the caller's own country, as a source. Config v2 and v3 accept the
pairs this lists to the caller.

The list of regions an app shows comes from `GET /v2/vpn/availability`: every available region
with a non-empty server list, with its `is_premium` flag, non-premium ones first.

## How load is spread

There is no scheduler on the backend and no measurement of server load. The spreading is done in
two places:

- **In the app**, by Xray. The configuration contains all usable exit servers of the region and
  a balancer over them. Without a bridge it is `roundrobin`: new connections go to the servers in
  turn. With a bridge it is `leastPing`: Xray sends new connections to the path with the lowest
  measured delay, from the observatory's probes. Each new connection of each app is a separate
  choice, so the load of a region spreads over its servers in proportion to connections, not to
  bytes or to accounts.
- **In the subscription URL** (`GET /v1/sub/{token}`, for third-party clients;
  `src/usecases/api/vpn/subscription/`), by a hash. A new account is given credentials on one
  server per region, chosen as `sha256(account id : region id) mod number of servers`
  (`_pick` in `credentials.py`). The same account always gets the same server; different
  accounts land on different servers. When the config is bridged, one bridge is chosen the same
  way. Every server the account already holds credentials on is served too. The plain format
  is one `trojan://` link per server, and the third-party client chooses among them; the Xray
  JSON format is one configuration per region, built by the same builder as `/v3/vpn/config`.

What the code does not do: weights, a capacity limit per server, least-connections or
least-traffic selection on the backend, or leaving out a server because the status service
reports it offline. A server leaves the configurations only when its `is_available` flag is
cleared.

Premium ordering: for a paid account the premium servers are sorted before the others
(`get_servers`). With a `roundrobin` or `leastPing` balancer the order has no effect on which
server is used.

## Bridges

Which requests are bridged:

| Where | Rule | Code |
|---|---|---|
| `/v4/vpn/config`, `/v3/vpn/config`, `/v2/vpn/config` | The request's country by geo-IP is in `VPN_BRIDGE_COUNTRIES` | `is_bridged_country` in `vpn/bridging.py` |
| `/v1/sub/{token}`, Xray JSON format | `?bridge=1` or `?bridge=0` decides; otherwise the same rule, and a bridged account stays bridged for 30 days | `bridging` in `subscription/serve.py` |
| `/v1/sub/{token}`, `trojan://` links | Never: a link cannot express a chain | `test_links_never_use_bridges` |

The country comes from the country database (DB-IP Lite, `deps/downloads.lock`;
`src/sdk/geolocation/`) and the `X-Real-IP` header or the peer address
(`src/sdk/web/dependencies/location.py`). Without the database every request is from `UNKNOWN`
and nothing is bridged.

Which bridges: all available, deployed bridges whose `is_premium` equals the account's plan. A
free account uses the non-premium bridges, a paid account the premium ones. Bridges are not tied
to a region: the same bridges are put in front of every region and every per-country target.

A bridged configuration contains no direct path to the exit servers: if every bridge fails, the
balancer falls back to `blackhole`. The class constant `BRIDGE_MIXED_MODE` (off) would add the
direct outbounds as the main balancer and the bridged ones as a `leastPing` fallback; it is not a
setting.

## TLS client fingerprint

Every Trojan outbound reaches its server over WebSocket in TLS. Without more, Xray makes the TLS
handshake with Go's TLS library, whose ClientHello is its own. With `tlsSettings.fingerprint` it
builds the ClientHello with uTLS instead, the way the browser it names does.

`POST /v4/vpn/config` takes the request of `/v3/vpn/config` and returns its configuration with
the fingerprint `V4_TLS_FINGERPRINT` (`vpn/tls_fingerprint.py`), one of `TlsFingerprint`. Without
it the configuration is byte for byte the one of `/v3`
(`tests/vpn/test_get_config_tls_fingerprint.py` against `tests/vpn/fixtures/config_v3.json`).
`/v3` and `/v2` never carry one, so an app whose Xray-core was not checked with fingerprints keeps
the configuration it was built for; an app moves to `/v4` in a release of its own.

Which outbounds: every Trojan outbound of the configuration, in the main region and in every
per-country region: `straight_<cc>_`, `bridge_<cc>_` and `proxied_<cc>_`. Each of their TLS
handshakes is the client's: a `proxied_<cc>_` outbound runs its TLS inside the connection of its
bridge (`proxySettings.transportLayer`), from the client's Xray to the exit server; the bridge
only passes the bytes on and makes no handshake of its own. The subscription (`/v1/sub/{token}`,
both formats) gets none: the client app there is someone else's and picks its own.

## Accesses and the pool

An access is created on a node by the node's gateway API (`POST /api/v1/users/`, see
[dualityvpn/node](https://github.com/dualityvpn/node)) with a random id and password; the id is
not the account id (`VPNXRAYDualityAdapter.issue_access` in
`src/adapters/vpn_server/xrayduality.py`).
The account is found again from that id when traffic is read.

For each server of a configuration, `_get_or_issue_access` takes, in this order:

1. the account's active access on that server;
2. with `ACCESS_POOL_ENABLED`, a free access from the server's pool, claimed atomically (MongoDB
   `findOneAndUpdate`, oldest first) by writing the account id into it;
3. a new access, created on the node while a per-server lock is held
   (`issueAccessServer:<server id>`). The lookup is repeated under the lock so that two requests
   of the same account do not create two credentials.

Requests of one account are serialised by the lock `issueAccessUser:<account id>`. An app config
request creates accesses on every server of the region and every bridge it uses. The
subscription URL creates at most `SUBSCRIPTION_MAX_ISSUE_PER_REQUEST` per request, waits at most
`SUBSCRIPTION_ISSUE_TIMEOUT` seconds, never more than `SUBSCRIPTION_MAX_CONCURRENT_ISSUES` at once
across the service, and does not use the pool.

The pool (`src/interfaces/vpn/access_pool.py`): accesses created on a server ahead of time with
the placeholder account id `00000000-0000-0000-0000-000000000000` and `is_pooled: true`. The
heartbeat process (`tick_pool` in `src/application/heartbeat/bootstrap.py`) runs every
`TRAFFIC_MONITOR_HEARTBEAT` seconds; for every deployed Xray server whose free pool is below
`ACCESS_POOL_MIN_SIZE`, it creates accesses up to `ACCESS_POOL_DEFAULT_SIZE`, at most 5 requests to
one node at a time, under the lock `poolProvision:<server id>`. `GET /v1/admin/pool/status` shows
each available exit server's pool size and whether it is at least the minimum.

## Operator tasks

The admin API uses HTTP basic auth with `MANAGEMENT_USER` and `MANAGEMENT_PASSWORD`
(`src/application/web/endpoints/admin.py`). The operator Telegram bot offers the same server and
region actions ([Operator tools](https://github.com/dualityvpn/backend/wiki/Operator-Tools)).

### Add a region

```
curl -u "$ADMIN" -X POST "$API/v1/admin/region" \
     -H 'content-type: application/json' -d '{"country_code": "DE", "is_premium": false}'
```

The region is created available and empty. A country needs a region before a server of that
country can register, bridges included.

### Add a server

A server is registered with `POST /v1/system/discover/xrayduality`. The public node repository
does not send this request; whatever installs the node, or the operator, sends it once the node
answers. The body is the server document and `DISCOVERY_KEY`. Example values:

```
curl -X POST "$API/v1/system/discover/xrayduality" -H 'content-type: application/json' -d '{
  "access_key": "<DISCOVERY_KEY>",
  "server": {
    "uuid": "<new random uuid>",
    "protocol": "xray_duality",
    "country_code": "DE",
    "is_bridge": false,
    "is_premium": false,
    "is_available": true,
    "server": {
      "server_id": "<the same uuid>",
      "address": "192.0.2.10",
      "domain_name": "de-01.example.net",
      "cdn_domain_name": "de-01.example.net",
      "api_path": "<http_api_path of the node>",
      "user": "<basic auth user of the node API>",
      "password": "<basic auth password of the node API>",
      "port": 443,
      "mode": {"ws_path": "/<ws_path of the node>"}
    }
  }
}'
```

How the fields meet the node's template variables: `domain_name` is `${domain}`; `api_path` is
`${http_api_path}`, and the backend calls `https://<domain_name>/<api_path>/api/v1/...` with
`user` and `password`; `mode.ws_path` is the WebSocket path the client uses, the node's
`${ws_path}`. `address` must be an IPv4 address. `server.server_id` must be given: its default
cannot be built (see "Limits").

What registration does (`DiscoverVPNServerUseCase`): refuses a wrong key, an id that exists and a
country without a region; sets `is_deployed`; stores the server; appends an exit server's id to
its country's region; posts a "server discovered" event to the operators' channel when the herald
is on. A server registered without `"is_available": true` is stored disabled and must be enabled.

### Make a server a bridge

Register it with `"is_bridge": true`. It is stored, not added to any region, and used for bridged
requests of the matching plan. Bridges in front of free accounts need `"is_premium": false`;
bridges for paid accounts need `"is_premium": true`.

No endpoint changes `is_bridge` or `is_premium` of a registered server. To change either, edit
the document in the `servers` collection, or remove the server and register it again with a new
id.

### Group servers into a region

Registration puts an exit server into the region of its country. To change a region's list:

```
curl -u "$ADMIN" -X POST "$API/v1/admin/region/$REGION_ID/add/$SERVER_ID"
curl -u "$ADMIN" -X POST "$API/v1/admin/region/$REGION_ID/remove/$SERVER_ID"
```

Adding requires a deployed server not already in the list. The country of the server is not
checked: a region can list a server of another country, and one server can be in several regions.
A bridge added to a region is still never used as an exit there. Moving a server between regions
is a remove followed by an add. Per-country routing (`routing.geo`) finds servers by their
`country_code`, not by region membership.

### Take a server or a region out of rotation

```
curl -u "$ADMIN" -X POST "$API/v1/admin/server/$SERVER_ID/disable"    # or /enable
curl -u "$ADMIN" -X POST "$API/v1/admin/region/$REGION_ID/disable"    # or /enable
```

A disabled server is left out of every configuration and subscription served after that. A
disabled region is not offered and its config requests answer `404`. Neither revokes the
credentials already handed out: an app keeps the configuration it has until it asks again, and
the node keeps accepting those credentials.

`POST /v1/system/discover/xrayduality/destroy` with `server_uuid` and `access_key` marks a server
neither deployed nor available; it is meant to be called when the machine is deleted.

## Settings

Defaults from `src/settings.py`.

| Setting | Default | What it changes here |
|---|---|---|
| `DISCOVERY_KEY` | none, required | The key a server presents to register and to be removed |
| `ACCESS_POOL_ENABLED` | `false` | Claiming from the pool, and the heartbeat filling it |
| `ACCESS_POOL_DEFAULT_SIZE` | `30` | Free accesses a pool is filled up to |
| `ACCESS_POOL_MIN_SIZE` | `20` | Below this a pool is filled; the "healthy" mark of the pool status |
| `ACCESS_POOL_MAX_SIZE` | `50` | Not read by any code |
| `TRAFFIC_MONITOR_HEARTBEAT` | `60` | Seconds between heartbeat passes (pool, traffic) |
| `SUBSCRIPTION_MAX_ISSUE_PER_REQUEST` | `6` | New credentials one subscription fetch may create |
| `SUBSCRIPTION_ISSUE_TIMEOUT` | `8` | Seconds a subscription fetch waits for them |
| `SUBSCRIPTION_MAX_CONCURRENT_ISSUES` | `4` | Subscription credentials being created at once, service-wide |
| `VPN_DIRECT_DOMAINS` | empty | Hosts routed to `direct_out` ahead of every other rule |
| `VPN_BRIDGE_COUNTRIES` | empty | Countries (ISO alpha-2) whose requests, by geo-IP, are bridged. Empty: nothing is |

Fixed in code, not settings: `ALWAYS_ENABLE_BRIDGING` (off), `BRIDGE_MIXED_MODE` (off),
`BLOCK_TORRENT` (on), the 30 days of the subscription's bridge memory, the observatory's probe URL
and interval, the balancer strategies.

## Limits and what is not implemented

- Bridging goes by the country of the request only. Bridging everyone needs a code change
  (`ALWAYS_ENABLE_BRIDGING`).
- A bridge is chosen by plan only. There is no bridge per region, per exit country or per
  network, and the app configuration includes every bridge of the plan. A plan with no bridge
  gets direct paths even when the request is bridged.
- No server-side balancing, weights or capacity limits; no automatic removal of a server the
  status service reports offline.
- No endpoint to change a server's `is_bridge` or `is_premium`, a region's `is_premium`, or to
  delete a region.
- Disabling a server or a region does not revoke credentials.
- A region's `is_premium` is shown to apps and used by `availableRoutes` and the subscription's
  order. The config endpoint does not check it: a free account asking for a premium region gets
  the non-premium servers listed in it, if there are any.
- Per-country routing reads servers with `get_servers_by_countries`, which does not exclude
  bridges: a bridge whose `country_code` is a requested target country is used there as an exit.
- Destroying a server does not take it out of its region's list: `mutate_region` in
  `src/usecases/api/internal/destroy/usecase.py` tests `server.uuid not in region` instead of
  `region.servers`, which is always true, so it returns early. The server is not used, because it
  is no longer available or deployed, but it is still counted in the region.
- Registration requires `server.server_id`: the model's default (`Field(default_factory=UUID)` in
  `src/model/vpn/server.py`) raises when it is used.
- The heartbeat fills pools for every deployed server, including disabled ones and bridges.
- `/v1/vpn/availability` and `/v1/vpn/config/{server_id}` are switched off in code. The leaf
  configuration format of `VPNGetVPNConfigV2UseCase.create_leaf_config` (a `failover` group in
  random order) is no longer served by any endpoint; the class remains as the base of the v3
  use case.
- Only Xray (Trojan) servers work in configurations and pools. An Outline server is registered
  without a country (`acknowledge_outline`), so registration finds no region for it, and the v3
  builder only writes Trojan outbounds.
