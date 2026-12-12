"""Settings and the product catalogue every test runs with.

The code ships no secrets (see application.setup.secrets), and an empty signing key is refused
by PyJWT, so the suite gets its own values before any application module is imported.

The catalogue is the config package's example unless DUALITY_CONFIG_CATALOG names another
directory (the deployed one, to check the suite against it). Tests take its products from
test.fakes.catalog, never as literals.
"""
import os

import duality_config

os.environ[duality_config.CATALOG_ENV] = (
    os.environ.get(duality_config.CATALOG_ENV) or duality_config.example_catalog_path()
)

from settings import Settings  # noqa: E402

Settings.JWT_SECRET = "test-signing-secret-not-used-anywhere-else"
Settings.MANAGEMENT_USER = "test-operator"
Settings.MANAGEMENT_PASSWORD = "test-operator-password"
Settings.DISCOVERY_KEY = "test-discovery-key"
