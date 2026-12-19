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
[Google Play](https://play.google.com/store/apps/details?id=com.fprojects.duality&referrer=utm_source%3Dgithub%26utm_medium%3Dreadme%26utm_campaign%3Dopen-source%26utm_content%3Dbackend)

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

- Accounts: e-mail and password, Firebase, Telegram and one-time login links; profile, devices, account deletion.
- VPN access: regions and servers, a complete Xray configuration (Trojan over WebSocket and TLS),
  a subscription URL for third-party clients, bridges in front of exit servers.
- Traffic packages with a limit and a lifetime; usage read from the servers as byte counters per account.
- Plans and payments: Adapty webhooks (App Store, Google Play, Stripe), Telegram Stars, the
  catalogue's payment methods through installed providers.
- Referrals, promo codes, voucher keys for resellers and partner sales.
- A customer Telegram bot with a Mini App, an operator bot and an admin API.

Products, prices and plans are not in this code: they come from the
[`duality-config`](https://github.com/dualityvpn/config) package. `/docs` on a running instance
lists every endpoint.

## Quickstart

```
cp selfhost/settings.example.toml selfhost/settings.toml
# set JWT_SECRET, MANAGEMENT_USER, MANAGEMENT_PASSWORD and DISCOVERY_KEY in it
docker compose -f selfhost/compose.yml up --build
```

The API answers on `http://127.0.0.1:15001`. Put a TLS reverse proxy in front before anything
outside the machine uses it. Tests (Python 3.11 and [uv](https://docs.astral.sh/uv/), no network):

```
make install
make test
```

`make` lists the other targets.

## Documentation

The documentation is in the [wiki](https://github.com/dualityvpn/backend/wiki):

- [Features](https://github.com/dualityvpn/backend/wiki/Features) and [Architecture](https://github.com/dualityvpn/backend/wiki/Architecture)
- [Build and run](https://github.com/dualityvpn/backend/wiki/Build-and-Run), [Self-hosting](https://github.com/dualityvpn/backend/wiki/Self-Hosting),
  [Configuration](https://github.com/dualityvpn/backend/wiki/Configuration), [Tests](https://github.com/dualityvpn/backend/wiki/Tests)
- [Routing](https://github.com/dualityvpn/backend/wiki/Routing), [Operator tools](https://github.com/dualityvpn/backend/wiki/Operator-Tools), [Telegram](https://github.com/dualityvpn/backend/wiki/Telegram),
  [Payment methods](https://github.com/dualityvpn/backend/wiki/Payment-Methods), [Vouchers](https://github.com/dualityvpn/backend/wiki/Vouchers), [Partners](https://github.com/dualityvpn/backend/wiki/Partners)
- [Privacy and security facts](https://github.com/dualityvpn/backend/wiki/Privacy-and-Security-Facts), [Built on](https://github.com/dualityvpn/backend/wiki/Built-On)
- [Code style](docs/CODESTYLE.md)

## Other repositories

[node](https://github.com/dualityvpn/node) (the VPN servers) ·
[config](https://github.com/dualityvpn/config) (products, plans, strings) ·
[ios](https://github.com/dualityvpn/ios) (iOS and macOS) ·
[flutter](https://github.com/dualityvpn/flutter) (Android and Windows) ·
[site](https://github.com/dualityvpn/site)

## Licence

[AGPL-3.0](LICENSE). If you run a modified copy of this backend as a service, the licence requires
you to offer its source to the users of that service.

A commercial licence without that condition is available: write through the
[contact form](https://dualityvpn.io/contact-us?utm_source=github&utm_medium=readme&utm_campaign=open-source&utm_content=backend) of the site.

The licence covers the code. The Duality VPN name and logo are not licensed under it.
