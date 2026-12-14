# Payment methods outside the stores

The catalogue can sell its subscriptions with payment methods of its own besides the app stores,
Stripe and Telegram Stars (duality-config 9.0.0: `paymentMethods` of `plans.json`, a label per
language and the Adapty custom store its payments are registered in; `stores.external.<method>` of a
product, its price and currency). The code never names a
method: its id means something only in the catalogue and in the operator's settings.

A **provider** takes the payments of a method. It lives in a package that is not part of this
repository (the operator's private payment providers, see "Build"); without one, every method is
shown with its prices and answers "temporarily unavailable", and nothing is charged anywhere.

## Providers

A provider package registers an entry point in the group `duality.payments`, named after the
provider. The entry point loads a callable `(method_id, settings) -> PaymentProvider`
(`usecases/api/subscription/payment_methods/providers.py`, `ProviderFactory`); the protocol is in
`protocol.py`:

| Call | Given | Answers |
|---|---|---|
| `checkout(order)` | `CheckoutOrder`: our `reference` of the payment (a UUID), the `buyer` (account id, e-mail, Telegram id), the product and its price with the method | `CheckoutSession`: the `payment_url` the buyer pays at and the provider's `external_id` of the payment |
| `notice(callback)` | `PaymentCallback`: a request to the method's callback address as it came (headers with lower-case names, the raw body) | `PaymentNotice`: the payment's `external_id`, our `reference` when the provider sent it back, the `outcome`, the payment's `amount` and `currency`, `refunded_amount` so far. Raises `PaymentCallbackRefused` (401, 17004) for a request that is not the provider's |

A method is paid with only when the setting `PAYMENT_METHODS` (Vault) binds it to an installed
provider:

```json
{"<method id>": {"provider": "<entry point name>", "settings": {"<name>": "<string>"}}}
```

`settings` are the provider's own (its credentials among them) and reach only the provider. The
bindings are read once per process: a method whose entry is unreadable, whose provider is not
installed, or whose provider fails to load is logged (the error's type only) and stays unavailable.

## API

| Method | Path | Auth | Purpose |
| --- | --- | --- | --- |
| GET | `/v1/payments/methods?language=<code>` | `profile.read` | The methods that sell a product: `method_id`, `label`, `available` (a provider takes it), `prices` (`product_id`, `access_level`, `period_months`, `price`, `currency`) in catalogue order |
| POST | `/v1/payments/methods/{method_id}/checkout` | `profile.write` | Body `{"product_id": ...}`. The provider makes the payment for the token's account; it is recorded `PENDING` and `payment_url` is answered. 404 (17001): the method does not price the product; 503 (17002): no provider |
| POST | `/v1/payments/methods/{method_id}/callback` | the provider's own (its headers) | The address set in the provider's account. 200 `{"status": <payment status>}` when the report is taken; 404 (17003) no provider; 401 (17004) refused by the provider; 404 (17005) an unknown payment; 409 (17006) a report that does not match the payment; 503 (17007) not registered in Adapty yet. Any answer but 200 makes the provider send the report again |

## Payments

`external_payments` (`model/payments/external.py`) holds one document per checkout: our `uuid` (the
reference the provider echoes), `method_id`, `external_id` (unique per method), the account, the
product, `amount` and `currency` as charged, `status`, `refunded_amount`, and once granted
`granted_at`, `paid_at`, `adapty_transaction_id`, `access_until`.

`ExternalPaymentLedger` (`ledger.py`) applies a notice under a lock of the payment; reports repeat
and come in any order, so each is decided from the payment as stored:

| Outcome | Effect |
|---|---|
| `pending` | Nothing is decided yet (the payment was made, the money is on its way): nothing changes |
| `paid` | The period is registered in Adapty once (see below); `PENDING`, `FAILED` and `DISPUTED` become `PAID` |
| `not_paid` | `PENDING` becomes `FAILED`; a payment reported paid stays so |
| `partially_refunded` | Granted if it was not; `PARTIALLY_REFUNDED`, `refunded_amount` as the provider totals it. The access stays (the rest is credited). Each new refund is alerted (`EXTERNAL_PAYMENT_PARTIALLY_REFUNDED`) |
| `disputed` | Granted if it was not; `DISPUTED`, alerted once (`EXTERNAL_PAYMENT_DISPUTED`). The access stays: the money is held, not returned |
| `refunded` | The refund is registered in Adapty on the period's own transaction (its webhook ends the tier while it is this purchase's), `REFUNDED`, alerted (`EXTERNAL_PAYMENT_REFUNDED`). Final: nothing after it grants again |

Before any of these, our reference, the amount and the currency of the notice must match the
payment; otherwise nothing changes, the provider gets 409 and an operator an alert
(`EXTERNAL_PAYMENT_MISMATCH`). When Adapty does not take a period or a refund, nothing changes, the
provider gets 503 and repeats the report, and an operator is alerted (`EXTERNAL_PAYMENT_NOT_REGISTERED`).

**Adapty.** A payment is one non-renewing period of its product from the moment it is first
reported paid (`add_months`), registered like a voucher or a Stars charge: `register_external_purchase`
in the method's custom store (`adaptyStore` of the method in the catalogue, set up in Adapty with every
product under its `stores.customStore` id), the provider's id as the transaction id, the price and
currency as charged. Adapty's webhook then writes
the tier; `recorded_purchase` finds the payment by `adapty_transaction_id`, so an expiry or refund ends
the tier only while it is this purchase's. A purchase made while a longer subscription runs does not
extend it (as for every custom store).

## Clients

The bot's `/plans` (docs/TELEGRAM.md) and the site's plan pages list the methods; for an available
one they open `payment_url`.

## Build

`deps/downloads.lock` pins the private payment providers by tag (`[private payment providers]`). The
deploy clones them with `PROVIDERS_REPO_URL` (repository secret: a clone URL with a read token) into
`providers/package` (`FETCH_ONLY=providers sh deps/fetch.sh`; the clone keeps no `.git`), and
`docker/app.Dockerfile` installs that package into the service's environment without dependencies.
Without the secret, or in a clone of this repository, nothing is installed and the service runs with
no providers.
