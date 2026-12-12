"""A process does not start on a catalogue directory the config package cannot read, or that lacks a value the backend needs."""
import json
import logging
import shutil
from pathlib import Path

import duality_config
import pytest
from duality_config.catalog import InstalledConfig

from application.setup.catalog import require_catalog
from model.traffic.catalogue import CatalogueError


@pytest.fixture
def catalogue(monkeypatch):
    """Points DUALITY_CONFIG_CATALOG at a directory; what the package read is dropped before and after."""
    def use(directory: str) -> None:
        monkeypatch.setenv(duality_config.CATALOG_ENV, directory)
        InstalledConfig.forget()
    yield use
    monkeypatch.delenv(duality_config.CATALOG_ENV, raising=False)
    InstalledConfig.forget()


def test_without_the_variable_the_package_catalogue_is_used(catalogue, monkeypatch):
    monkeypatch.delenv(duality_config.CATALOG_ENV, raising=False)
    InstalledConfig.forget()

    assert require_catalog() == duality_config.catalog_dir()


def test_an_empty_variable_means_the_package_catalogue(catalogue, monkeypatch):
    monkeypatch.delenv(duality_config.CATALOG_ENV, raising=False)
    InstalledConfig.forget()
    default = duality_config.catalog_dir()
    catalogue("")

    assert require_catalog() == default


def test_a_directory_with_the_three_documents_is_used_and_logged(catalogue, caplog):
    catalogue(duality_config.example_catalog_path())

    with caplog.at_level(logging.INFO, logger="application.setup.catalog"):
        directory = require_catalog()

    assert directory == Path(duality_config.example_catalog_path()).resolve()
    assert [record.getMessage() for record in caplog.records] == [f"Product catalogue: {directory}"]


def test_a_directory_that_does_not_exist_stops_the_start(catalogue, tmp_path):
    catalogue(str(tmp_path / "catalog"))

    with pytest.raises(duality_config.CatalogNotFound, match="is not a directory"):
        require_catalog()


@pytest.mark.parametrize("missing", ["products.json", "plans.json", "paywalls.json"])
def test_a_directory_without_a_document_stops_the_start(catalogue, tmp_path, missing):
    shutil.copytree(duality_config.example_catalog_path(), tmp_path / "catalog")
    (tmp_path / "catalog" / missing).unlink()
    catalogue(str(tmp_path / "catalog"))

    with pytest.raises(duality_config.CatalogNotFound, match=missing):
        require_catalog()


def test_a_catalogue_without_a_free_plan_number_stops_the_start(catalogue, tmp_path):
    shutil.copytree(duality_config.example_catalog_path(), tmp_path / "catalog")
    plans = tmp_path / "catalog" / "plans.json"
    document = json.loads(plans.read_text("utf-8"))
    del document["plans"]["free"]["recurringTtlDays"]
    plans.write_text(json.dumps(document), "utf-8")
    catalogue(str(tmp_path / "catalog"))

    with pytest.raises(CatalogueError, match="plans.free has no recurringTtlDays"):
        require_catalog()


def test_a_catalogue_without_the_voucher_block_stops_the_start(catalogue, tmp_path):
    shutil.copytree(duality_config.example_catalog_path(), tmp_path / "catalog")
    plans = tmp_path / "catalog" / "plans.json"
    document = json.loads(plans.read_text("utf-8"))
    del document["voucher"]
    plans.write_text(json.dumps(document), "utf-8")
    catalogue(str(tmp_path / "catalog"))

    with pytest.raises(KeyError, match="voucher"):
        require_catalog()


def test_a_catalogue_without_the_partners_block_stops_the_start(catalogue, tmp_path):
    shutil.copytree(duality_config.example_catalog_path(), tmp_path / "catalog")
    plans = tmp_path / "catalog" / "plans.json"
    document = json.loads(plans.read_text("utf-8"))
    del document["partners"]
    plans.write_text(json.dumps(document), "utf-8")
    catalogue(str(tmp_path / "catalog"))

    with pytest.raises(KeyError, match="partners"):
        require_catalog()
