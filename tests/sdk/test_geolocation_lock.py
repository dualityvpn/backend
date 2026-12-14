"""
deps/downloads.lock puts the country and ASN databases where GeolocationService reads them.

The geoip-init image runs deps/fetch.sh with FETCH_ONLY=files and FETCH_ROOT=/opt, so a destination
`geoip/<name>` lands in /opt/geoip/<name>, the default GEOIP_DIR; `make fetch` puts the same
files in ./geoip for a run without Docker (GEOIP_DIR = "geoip").
"""
from pathlib import Path

from sdk.geolocation import GeolocationService

ROOT = Path(__file__).resolve().parents[2]
FETCH_ROOT_IN_IMAGE = "/opt"


def _file_destinations() -> list[str]:
    """Every `to` path of the public files of deps/downloads.lock (the blocks other than [private assets])."""
    destinations = []
    section = ""
    for line in (ROOT / "deps" / "downloads.lock").read_text().splitlines():
        line = line.strip()
        if line.startswith("[") and line.endswith("]"):
            section = line[1:-1].strip()
        elif section != "private assets" and line.partition("=")[0].strip() == "to":
            destinations.append(line.partition("=")[2].strip())
    return destinations


class TestGeolocationLock:
    def test_lock_holds_exactly_the_two_databases_the_service_reads(self) -> None:
        assert sorted(_file_destinations()) == sorted([
            f"geoip/{GeolocationService.COUNTRY_DATABASE}",
            f"geoip/{GeolocationService.ASN_DATABASE}",
        ])

    def test_image_puts_them_in_the_volume_the_apps_mount(self) -> None:
        dockerfile = (ROOT / "docker" / "geoip.Dockerfile").read_text()
        assert f"ENV FETCH_ROOT={FETCH_ROOT_IN_IMAGE}" in dockerfile
        # The image has no checkout of the private assets and no placeholders/: the public files only.
        assert "ENV FETCH_ONLY=files" in dockerfile
        directories = {str(Path(FETCH_ROOT_IN_IMAGE) / Path(d).parent) for d in _file_destinations()}
        assert directories == {"/opt/geoip"}
        for compose in ("docker-compose.yml", "selfhost/compose.yml"):
            assert "geoip-data:/opt/geoip:ro" in (ROOT / compose).read_text()
