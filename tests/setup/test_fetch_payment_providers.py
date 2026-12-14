"""deps/fetch.sh and the private payment providers of deps/downloads.lock: fetched only when asked, never left stale."""
import shutil
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
LOCK = """
[private payment providers]
tag = v0.1.0

[a public file]
url    = https://example.invalid/never-downloaded
sha256 = 0000
to     = never/written
"""


def a_checkout(tmp_path: Path) -> Path:
    """A copy of the script in an empty repository root, with a lock of the providers and one public file."""
    (tmp_path / "deps").mkdir()
    shutil.copy(ROOT / "deps" / "fetch.sh", tmp_path / "deps" / "fetch.sh")
    (tmp_path / "deps" / "downloads.lock").write_text(LOCK)
    return tmp_path


def fetch(checkout: Path, **env: str) -> subprocess.CompletedProcess:
    return subprocess.run(["sh", str(checkout / "deps" / "fetch.sh")], capture_output=True, text=True,
                          timeout=60, env={"PATH": "/usr/bin:/bin", **env})


class TestPaymentProviders:

    def test_without_their_repository_none_are_put_in_place_and_a_former_copy_is_removed(self, tmp_path):
        checkout = a_checkout(tmp_path)
        (checkout / "providers" / "package").mkdir(parents=True)
        (checkout / "providers" / "package" / "pyproject.toml").write_text("[project]\n")
        result = fetch(checkout, FETCH_ONLY="providers")
        assert result.returncode == 0, result.stderr
        assert "PROVIDERS_REPO_URL is not set" in result.stdout
        assert not (checkout / "providers" / "package").exists()

    def test_only_the_providers_are_fetched_when_asked_for(self, tmp_path):
        checkout = a_checkout(tmp_path)
        assert fetch(checkout, FETCH_ONLY="providers").returncode == 0
        assert not (checkout / "never").exists()

    def test_a_repository_without_the_tag_stops_the_fetch(self, tmp_path):
        checkout = a_checkout(tmp_path)
        result = fetch(checkout, FETCH_ONLY="providers", PROVIDERS_REPO_URL=str(tmp_path / "no-such-repository"))
        assert result.returncode != 0
        assert not (checkout / "providers" / "package").exists()

    def test_the_lock_names_their_tag(self):
        lock = (ROOT / "deps" / "downloads.lock").read_text()
        block = lock.split("[private payment providers]")[1].split("[")[0]
        assert [line.split("=")[0].strip() for line in block.splitlines() if "=" in line] == ["tag"]
