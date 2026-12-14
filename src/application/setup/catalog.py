"""The product catalogue a process runs with, checked once when it starts.

Only the duality-config package reads the catalogue (wiki, "Build and run", "What a build downloads"): from the
directory named by DUALITY_CONFIG_CATALOG, or its example catalogue when the variable is unset or empty.
``require_catalog`` asks the package for every document of it once, so a deploy whose directory lacks one stops at
start with the package's CatalogNotFound, not at the first purchase; then it builds the backend's
data packages and their codes from it, so a catalogue that lacks a number or a product the backend
needs stops the start too (model.traffic.catalogue.CatalogueError), and so does one without the price a
voucher redemption is reported to Adapty at or without the terms partner sales are counted and paid by.
"""
import logging
from pathlib import Path

import duality_config
from duality_config.catalog import InstalledConfig

from model.traffic.catalogue import PackageCatalogue
from model.traffic.package_code import PackageCodes

logger = logging.getLogger(__name__)


def require_catalog() -> Path:
    """The catalogue directory in use, after the package has read each of its documents.

    Raises:
        duality_config.CatalogNotFound: the directory does not exist or lacks a document.
        model.traffic.catalogue.CatalogueError: the catalogue lacks a free-plan number or a product
            giving one of the backend's packages, or gives a package two amounts or two packages one code.
        ValueError: a product names a package the backend does not have.
        KeyError: plans.json lacks the ``voucher`` or the ``partners`` block.
    """
    directory = duality_config.catalog_dir()
    duality_config.products()
    duality_config.plans()
    duality_config.paywalls()
    PackageCatalogue.installed()
    PackageCodes.installed()
    InstalledConfig.voucher()
    InstalledConfig.partners()
    logger.info(f"Product catalogue: {directory}")
    return directory
