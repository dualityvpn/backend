import os
import msgpack
from sdk.settings import SettingMetaclass


class Settings(metaclass=SettingMetaclass):

    DISCOVERY_KEY = ""  # a secret with no default, see JWT_SECRET below
    # The public host name of this API, set per environment.
    APP_DOMAIN = "example.com"
    # Public host that serves the email-confirmation ("challenge") link.
    # MUST match the environment the account registered on so the token is
    # validated by the same stack that issued it (per-env, Vault-overridable).
    # Set per environment in Vault at {NAMESPACE}/data/{ENVIRONMENT}/{SERVICE_NAME}.
    # When left empty the link falls back to APP_DOMAIN (legacy behavior).
    CONFIRMATION_BASE_URL = ""
    # Hosts a client reaches outside the tunnel: the service's own API hosts, so the
    # app can talk to the backend whatever the tunnel does. Exact domains (config v3
    # and the subscription) and domain suffixes (config v2). Empty: no such rule.
    VPN_DIRECT_DOMAINS: list[str] = []
    VPN_DIRECT_DOMAIN_SUFFIXES: list[str] = []
    # Countries (ISO 3166-1 alpha-2) whose requests, by geo-IP, get configurations chained through
    # the bridge servers (docs/ROUTING.md, "Bridges"). Empty: nothing is bridged.
    VPN_BRIDGE_COUNTRIES: list[str] = []
    SENTRY_DSN = None
    IS_SENTRY_LOGGING_ENABLED = False
    IS_SENTRY_TRACING_ENABLED = False

    NAMESPACE = "services"
    ENVIRONMENT = "staging"
    SERVICE_NAME = "user-api"

    # Switches the settings layer turns into a real bool, whatever type Vault
    # stores them with (sdk.settings.parse_boolean).
    BOOLEAN_SETTINGS = ("ADAPTY_PROFILE_SYNC_ENABLED",)
    # Read as ints whatever type Vault stores them with; the code default when
    # missing or not a number (sdk.settings.parse_integer).
    INTEGER_SETTINGS = (
        "TELEGRAM_INIT_DATA_MAX_AGE",
        "SUBSCRIPTION_UPDATE_INTERVAL_HOURS",
        "SUBSCRIPTION_MAX_ISSUE_PER_REQUEST",
        "SUBSCRIPTION_ISSUE_TIMEOUT",
        "SUBSCRIPTION_MAX_CONCURRENT_ISSUES",
        "RATE_LIMIT_SUBSCRIPTION_REQUESTS",
        "RATE_LIMIT_SUBSCRIPTION_WINDOW",
        "RATE_LIMIT_SUBSCRIPTION_TOKEN_REQUESTS",
        "RATE_LIMIT_SUBSCRIPTION_TOKEN_WINDOW",
        "RATE_LIMIT_VOUCHER_REDEEM_REQUESTS",
        "RATE_LIMIT_VOUCHER_REDEEM_WINDOW",
        "RATE_LIMIT_PARTNER_CHANGE_REQUESTS",
        "RATE_LIMIT_PARTNER_CHANGE_WINDOW",
        "RATE_LIMIT_PARTNER_PUBLIC_REQUESTS",
        "RATE_LIMIT_PARTNER_PUBLIC_WINDOW",
        "RATE_LIMIT_PARTNER_CLICK_REQUESTS",
        "RATE_LIMIT_PARTNER_CLICK_WINDOW",
        "RATE_LIMIT_PARTNER_LINK_CLICKS",
        "RATE_LIMIT_PARTNER_LINK_CLICKS_WINDOW",
    )

    # Lists of strings whatever type they are stored with: a list, or one
    # comma-separated string (sdk.settings.parse_list).
    LIST_SETTINGS = (
        "VPN_DIRECT_DOMAINS",
        "VPN_DIRECT_DOMAIN_SUFFIXES",
        "VPN_BRIDGE_COUNTRIES",
    )

    DEBUG = True

    SYSTEM_USER_UUID = "ec5fadf2-4f7b-4bb6-9f60-d440959a2c8d"
    SIGNUP_ENABLED = False
    SIGNUP_CHALLENGE_ENABLED = False

    TRAFFIC_MONITOR_ENABLED = False
    TRAFFIC_CONTROL_ENABLED = False
    TRAFFIC_LOG_ENABLED = False
    TRAFFIC_MONITOR_HEARTBEAT = 60
    # Free-tier enforcement. When True, free users are granted a welcome package
    # (once) at signup and a recurring default cap renewed every reset period, and
    # traffic beyond the cap suspends usage. The amounts and the period are the
    # catalogue's free plan (plans.free: welcomeGb, recurringMb, recurringTtlDays).
    #
    # DEFAULT IS OFF (False) DELIBERATELY. The enforcement capability ships in
    # this release, but it must NOT auto-enable on deploy: turning it on caps
    # EXISTING free users, whose current usage may already exceed the new cap and
    # would suspend them immediately.
    #
    # ROLLOUT: this is the CODE DEFAULT / fallback. In staging and production the
    # effective value comes from Vault at
    #   {NAMESPACE}/data/{ENVIRONMENT}/{SERVICE_NAME}
    # under the key `TRAFFIC_DEFAULT_LIMIT_ENABLED`. The operator enables
    # enforcement deliberately by setting that Vault key to true when ready
    # (ideally after a grace-notification to over-cap free users) -- not via
    # this deploy.
    TRAFFIC_DEFAULT_LIMIT_ENABLED = False

    ENABLE_APM = False
    ELASTIC_APM = {

    }
    HOST = "127.0.0.1"
    PORT = 5001
    # TODO Jwt secret
    # TODO Redis gateway

    # Secrets with no default: each deployment sets its own (Vault or .settings.toml), and the
    # web application refuses to start while one of them is empty or a placeholder
    # (application.setup.secrets).
    JWT_SECRET = ""
    MANAGEMENT_USER = ""
    MANAGEMENT_PASSWORD = ""

    # Rate Limiting Configuration
    RATE_LIMIT_ENABLED = False  # Global toggle for rate limiting
    RATE_LIMIT_AUTH_REQUESTS = 5  # Max auth requests per window
    RATE_LIMIT_AUTH_WINDOW = 60  # Window in seconds (1 minute)
    RATE_LIMIT_REFRESH_REQUESTS = 20  # Max refresh requests per window
    RATE_LIMIT_REFRESH_WINDOW = 60  # Window in seconds
    RATE_LIMIT_ADMIN_REQUESTS = 30  # Max admin requests per window
    RATE_LIMIT_ADMIN_WINDOW = 60  # Window in seconds
    RATE_LIMIT_ADMIN_AUTH_REQUESTS = 3  # Max admin auth attempts
    RATE_LIMIT_ADMIN_AUTH_WINDOW = 300  # Window in seconds (5 minutes)

    LOGSTASH = {
        "host": "",
        "port": 5000,
        'logstash': 'logstash',
        'http_request': 'audit',
    }

    PROJECT_ROOT = os.path.abspath(os.path.join(__file__, "../../"))
    # Directory of the country and ASN databases (deps/downloads.lock); a relative path is taken from
    # PROJECT_ROOT, so "geoip" is where `make fetch` puts them for a run without Docker.
    GEOIP_DIR = "/opt/geoip"
    SRC_ROOT = os.path.abspath(os.path.join(PROJECT_ROOT, "src"))

    WEB_TEMPLATE_DIR = os.path.join(SRC_ROOT, "application", "web", "site", "templates")
    SETTINGS_ROOT = os.path.abspath(os.path.join(PROJECT_ROOT, "src"))

    DEFERRED_JOBS_QUEUE_NAME = "deferred:tasks"
    DEFERRED_JOBS_HEALTHCHECK_NAME = "health:tasks"
    DEFAULT_BYTE_SERIALIZER = msgpack.packb
    DEFAULT_BYTE_DESERIALIZER = lambda b: msgpack.unpackb(b, raw=False)  # noqa

    # Email providers
    MAILERSEND_API_KEY = None
    # Address the service's e-mails are sent from.
    EMAIL_SENDER = "support@example.com"

    # FIREBASE SETTINGS
    # Service-account credentials dict for firebase_admin (loaded from Vault under
    # the FIREBASE_SETTINGS key, same shape as the service-account JSON file).
    # The "private_key" value must contain real newlines after JSON parsing
    # (i.e. stored with standard "\n" escapes in the Vault JSON).
    FIREBASE_SETTINGS: dict | None = None
    # DOCKER SETTINGS
    MONGO_DATABASE = {
        "label": "default_mongo",
        "dbms": "mongodb",
        "host": "mongo",
        "port": 27017,
        "db": "users",
        "user": "",
        "password": "",
        "auth_source": "admin",
    }
    REDIS_DATABASE = {
        "label": "default_redis",
        "dbms": "redis",
        "host": "127.0.0.1",
        "port": 32773,
        "db": 0
    }

    CLICKHOUSE_DATABASE = {
        # "label"   TODO add to gateway
        "host": "127.0.0.1",
        "port": 8123,
        "username": "change_me",
        "password": "change_me"
    }

    APNS = {
        "key": "",
        "key_id": "",
        "team_id": "",
        "topic": "",
        "is_sandbox": False
    }

    # HTTP basic auth pair Adapty sends with its webhooks ("Authorization header value" of the
    # webhook integration, as Basic base64(username:password)). No default: while it is unset
    # every webhook is refused.
    ADAPTY = {
        "username": "",
        "password": ""
    }

    # HTTP basic auth pair of the status service (https://<APP_DOMAIN>/status) that measures the
    # servers' health. No default; a deployment without that service leaves it unset and every
    # deployed server is polled.
    STATUS_SERVICE = {
        "username": "",
        "password": ""
    }

    TELEGRAM_HERALD_ENABLED = False
    TELEGRAM_HERALD_TOKEN = 'change_me'
    TELEGRAM_OFFICER_ENABLED = False
    TELEGRAM_CHANNEL_ID = 0
    TELEGRAM_HERALD_THREAD = 0
    TELEGRAM_BOT_ID = 0
    TELEGRAM_SUPER_USERS: set[str] = set()

    # The product's display name: the Telegram bot's name and menu button, the subscription profile title.
    PRODUCT_NAME = "Duality VPN"

    # Customer Telegram bot (not the herald/officer bots above), from Vault; see docs/TELEGRAM.md.
    # Bot API token; empty = Telegram login, invoices and the bot are off.
    TELEGRAM_CUSTOMER_BOT_TOKEN = ""
    # Secret Telegram sends with every update (32-256 of A-Z a-z 0-9 _ -); unusable = every update refused.
    TELEGRAM_WEBHOOK_SECRET = ""
    # HTTPS URL of the Mini App the bot's buttons open; empty = no buttons.
    TELEGRAM_MINI_APP_URL = ""
    # The bot's @username, optional: start-up registration touches nothing when the token is another bot.
    TELEGRAM_CUSTOMER_BOT_USERNAME = ""
    # Address the bot's /support and /paysupport give.
    TELEGRAM_SUPPORT_EMAIL = "support@example.com"
    # Site the bot's /terms links to: <this>/<locale>/legal/{tos,privacy,bandwidth}.
    TELEGRAM_SITE_URL = "https://example.com"
    # Full webhook URL; empty = this environment's public API host + /v1/telegram/webhook.
    TELEGRAM_WEBHOOK_URL = ""
    # Maximum age of Mini App initData, seconds.
    TELEGRAM_INIT_DATA_MAX_AGE = 3600

    # Subscription URL for VPN clients (GET /v1/sub/<token>); see docs/TELEGRAM.md, "Subscription URL".
    # Its scheme and host, per environment; empty = https:// + CONFIRMATION_BASE_URL, else APP_DOMAIN.
    SUBSCRIPTION_BASE_URL = ""
    # How often clients are asked to refresh, hours.
    SUBSCRIPTION_UPDATE_INTERVAL_HOURS = 2
    # Support link clients show; omitted when empty.
    SUBSCRIPTION_SUPPORT_URL = ""
    # Node credentials issued while a request waits, and for at most this many seconds.
    SUBSCRIPTION_MAX_ISSUE_PER_REQUEST = 6
    SUBSCRIPTION_ISSUE_TIMEOUT = 8
    # Node credentials being issued for subscriptions at once, service-wide.
    SUBSCRIPTION_MAX_CONCURRENT_ISSUES = 4
    RATE_LIMIT_SUBSCRIPTION_REQUESTS = 30  # Subscription fetches per IP per window
    RATE_LIMIT_SUBSCRIPTION_WINDOW = 60
    RATE_LIMIT_SUBSCRIPTION_TOKEN_REQUESTS = 12  # Fetches of one subscription per window
    RATE_LIMIT_SUBSCRIPTION_TOKEN_WINDOW = 60
    RATE_LIMIT_VOUCHER_REDEEM_REQUESTS = 10  # Voucher redemption attempts per account per window
    RATE_LIMIT_VOUCHER_REDEEM_WINDOW = 3600
    RATE_LIMIT_PARTNER_CHANGE_REQUESTS = 10  # Partner signups, wallet changes and payout requests per account per window
    RATE_LIMIT_PARTNER_CHANGE_WINDOW = 3600
    RATE_LIMIT_PARTNER_PUBLIC_REQUESTS = 120  # Lookups of a partner's public page (display name) per IP per window
    RATE_LIMIT_PARTNER_PUBLIC_WINDOW = 60
    RATE_LIMIT_PARTNER_CLICK_REQUESTS = 300  # Link page clicks reported per IP (usually the site's server) per window
    RATE_LIMIT_PARTNER_CLICK_WINDOW = 60
    RATE_LIMIT_PARTNER_LINK_CLICKS = 1200  # Clicks counted for one link per window; more are answered, not counted
    RATE_LIMIT_PARTNER_LINK_CLICKS_WINDOW = 3600

    # Access Pool Settings
    ACCESS_POOL_ENABLED = False
    ACCESS_POOL_DEFAULT_SIZE = 30
    ACCESS_POOL_MIN_SIZE = 20
    ACCESS_POOL_MAX_SIZE = 50

    # Stripe Settings
    STRIPE_SECRET_KEY = ""

    # The payment methods of the catalogue outside the stores and Stripe that can be paid with (Vault key
    # PAYMENT_METHODS): {"<method id>": {"provider": "<entry point of an installed provider>", "settings": {...}}},
    # the provider's own settings as strings. A method not here is shown and cannot be paid with (docs/PAYMENT_METHODS.md).
    PAYMENT_METHODS: dict = {}

    # Adapty Server API Settings
    ADAPTY_SECRET_KEY = ""  # Api-Key for Adapty Server API (e.g., secret_live_...)
    # Create an Adapty profile for every new account at sign-up (server-side API,
    # best-effort, done by the background worker). DEFAULT IS OFF; see
    # AdaptyClient.create_profile for what of the call has been verified live.
    # Enable per environment with the Vault key `ADAPTY_PROFILE_SYNC_ENABLED`
    # (settings are read at process start, so a change takes effect on restart
    # of the web and taskapp containers, no deploy).
    ADAPTY_PROFILE_SYNC_ENABLED = False
