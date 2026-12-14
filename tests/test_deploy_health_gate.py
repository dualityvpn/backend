"""
.github/workflows/main.yml: a deploy is green only if the web app answers.

The gate (everything after `docker compose up -d` in each job's remote script) is
taken out of the workflow file and run under bash with `curl`, `docker` and `sleep`
replaced by stubs. Container logs are never printed: they can hold secrets and the
output is kept by GitHub.
"""
import os
import re
import stat
import subprocess
import textwrap

import pytest

WORKFLOW = os.path.join(os.path.dirname(__file__), "..", ".github", "workflows", "main.yml")
UP = "docker compose up -d"
BUILD = "docker compose build "
FETCH = "ASSETS_REPO_URL='${{ secrets.ASSETS_REPO_URL }}' FETCH_ONLY=assets sh deps/fetch.sh --require-real"
PROVIDERS_FETCH = "PROVIDERS_REPO_URL='${{ secrets.PROVIDERS_REPO_URL }}' FETCH_ONLY=providers sh deps/fetch.sh"
ENDPOINT = "http://127.0.0.1:15001/.well-known/apple-app-site-association"
CONTAINER_LOG = "\n".join([
    "hvac.exceptions.VaultDown: Vault is sealed",
    'connecting with {"password": "hunter2", "user": "app"}',
    "VAULT_TOKEN=hvs.CAESIJ abc",
    "Authorization: Api-Key secret_live_123",
    "headers={'authorization': 'Bearer eyJhbGciOi.x.y'}",
    "api_key=sk_live_1, apikey: sk_live_2, API-KEY=sk_live_3",
])
LEAKS = ["hunter2", "hvs.CAESIJ", "secret_live_123", "eyJhbGciOi", "sk_live_1", "sk_live_2", "sk_live_3"]


def _scripts() -> dict[str, str]:
    """job name -> remote script, from the workflow text."""
    with open(WORKFLOW) as f:
        text = f.read()
    scripts = {}
    for job in ("deploy-staging", "deploy-production"):
        body = text.split(f"  {job}:")[1].split("\n  deploy-")[0]
        scripts[job] = textwrap.dedent(body.split("script: |\n")[1])
    return scripts


def _stub(directory, name, body):
    path = os.path.join(directory, name)
    with open(path, "w") as f:
        f.write(body)
    os.chmod(path, os.stat(path).st_mode | stat.S_IEXEC)


def _run_gate(tmp_path, job, answers_on_attempt):
    """Run the job's gate; the app starts answering on the given attempt (None = never)."""
    gate = _scripts()[job].split(UP + "\n", 1)[1]
    bin_dir = str(tmp_path)
    calls = tmp_path / "curl.calls"
    _stub(bin_dir, "curl", f'#!/bin/bash\necho "$@" >> "{calls}"\n'
                           f'[ "$(wc -l < "{calls}")" -ge "{answers_on_attempt or 10 ** 6}" ]\n')
    _stub(bin_dir, "sleep", "#!/bin/bash\nexit 0\n")
    log = tmp_path / "container.log"
    log.write_text(CONTAINER_LOG + "\n")
    _stub(bin_dir, "docker", f'#!/bin/bash\nif [ "$2" = "ps" ]; then echo "PS web-app-1 Restarting"; exit 0; fi\n'
                             f'echo "LOGS $@" >&2\ncat "{log}"\n')
    result = subprocess.run(
        ["bash", "-c", gate], capture_output=True, text=True,
        env={"PATH": f"{bin_dir}:{os.environ['PATH']}"}, timeout=60,
    )
    return result, calls.read_text().splitlines()


@pytest.mark.parametrize("job,branch,environment", [
    ("deploy-staging", "staging", "staging"),
    ("deploy-production", "production", "production"),
])
class TestHealthGate:

    def test_build_and_up_commands(self, job, branch, environment):
        script = _scripts()[job]
        before_gate = script.split(UP)[0] + UP
        assert before_gate.splitlines() == [
            "set -e  # a failed fetch or build stops here; the gate below must not vouch for the old containers",
            "# The checkout on the server and the networks of the proxies in front of it come from the environment's secrets.",
            "test -n '${{ secrets.SERVER_DEPLOY_PATH }}' || "
            f"{{ echo \"The secret SERVER_DEPLOY_PATH is not set in the {environment} environment\"; exit 1; }}",
            "test -n '${{ secrets.TRUSTED_PROXY_CIDRS }}' || "
            f"{{ echo \"The secret TRUSTED_PROXY_CIDRS is not set in the {environment} environment\"; exit 1; }}",
            "# The product catalogue comes from the private assets repository; "
            "its clone URL (with a read token) is a secret.",
            "test -n '${{ secrets.ASSETS_REPO_URL }}' || "
            f"{{ echo \"The secret ASSETS_REPO_URL is not set in the {environment} environment\"; exit 1; }}",
            "cd '${{ secrets.SERVER_DEPLOY_PATH }}'",
            "git fetch origin",
            f"git checkout {branch}",
            f"git reset --hard origin/{branch}",
            "# The catalogue (config/catalog/*.json, deps/downloads.lock) before the build, which copies config/ into the image.",
            "# The clone holds the token in its remote URL: it is removed whether or not the fetch succeeds.",
            FETCH + " || { rm -rf .assets-cache; exit 1; }",
            "rm -rf .assets-cache",
            "# The private payment providers (docs/PAYMENT_METHODS.md) when the secret PROVIDERS_REPO_URL "
            "(clone URL with a read",
            "# token) is set; without it the image has none and every payment method is shown as unavailable.",
            PROVIDERS_FETCH,
            "# Vault's address and token reach the containers when they start (docker-compose.yml reads .env),",
            "# not through build arguments, which stay readable in the image's layers; "
            "so does the catalogue's directory.",
            "( umask 077; printf 'VAULT_URL=%s\\nVAULT_TOKEN=%s\\nENVIRONMENT=%s\\nDUALITY_CONFIG_CATALOG=%s\\n' "
            "'${{secrets.VAULT_URL}}' '${{secrets.VAULT_TOKEN}}' " + f"'{environment}' '/code/config/catalog' > .env )",
            "docker compose build "
            f"--build-arg ENVIRONMENT={environment} "
            "--build-arg TRUSTED_PROXY_CIDRS='${{ secrets.TRUSTED_PROXY_CIDRS }}' "
            "--force-rm --no-cache --compress",
            UP,
        ]
        # No token is ever a build argument: it would stay readable in the image's layers.
        assert "--build-arg VAULT" not in script
        assert script.count(UP) == 1
        assert not re.search(r"rollback|git reset --hard HEAD|docker compose (down|stop|restart)", script)

    @pytest.mark.parametrize("unset", ["SERVER_DEPLOY_PATH", "TRUSTED_PROXY_CIDRS", "ASSETS_REPO_URL"])
    def test_an_unset_environment_secret_stops_the_deploy_before_the_checkout(
            self, tmp_path, job, branch, environment, unset):
        script = _scripts()[job].split("git fetch origin")[0]
        for name in ("SERVER_DEPLOY_PATH", "TRUSTED_PROXY_CIDRS", "ASSETS_REPO_URL"):
            script = script.replace("${{ secrets.%s }}" % name, "" if name == unset else str(tmp_path))
        result = subprocess.run(["bash", "-c", script], capture_output=True, text=True, timeout=60)
        assert result.returncode == 1
        assert f"The secret {unset} is not set in the {environment} environment" in result.stdout

    def test_the_catalogue_is_fetched_before_the_build_and_the_clone_is_removed(self, job, branch, environment):
        lines = _scripts()[job].splitlines()
        fetch = next(i for i, line in enumerate(lines) if line.startswith(FETCH))
        build = next(i for i, line in enumerate(lines) if BUILD in line)
        removed = [i for i, line in enumerate(lines) if line == "rm -rf .assets-cache"]
        assert fetch < build
        assert removed and fetch < removed[0] < build
        # Never printed: the URL holds a read token.
        assert not [line for line in lines if line.startswith("echo") and "secrets.ASSETS_REPO_URL" in line]

    def test_the_payment_providers_are_fetched_before_the_build_and_never_printed(self, job, branch, environment):
        lines = _scripts()[job].splitlines()
        fetch = lines.index(PROVIDERS_FETCH)
        build = next(i for i, line in enumerate(lines) if BUILD in line)
        assert fetch < build
        assert not [line for line in lines if line.startswith("echo") and "secrets.PROVIDERS_REPO_URL" in line]

    @pytest.mark.parametrize("fetch_succeeds", [True, False])
    def test_the_clone_with_the_token_does_not_stay_on_disk(self, tmp_path, job, branch, environment,
                                                           fetch_succeeds):
        """The fetch and removal lines run with `sh` stubbed: it makes the clone and succeeds or fails."""
        lines = _scripts()[job].splitlines()
        start = next(i for i, line in enumerate(lines) if line.startswith(FETCH))
        steps = "set -e\n" + "\n".join(lines[start:start + 2]) + "\ntouch built\n"
        bin_dir = tmp_path / "bin"
        bin_dir.mkdir()
        _stub(str(bin_dir), "sh", f"#!/bin/bash\nmkdir -p .assets-cache\nexit {0 if fetch_succeeds else 1}\n")
        result = subprocess.run(["bash", "-c", steps], capture_output=True, text=True, cwd=tmp_path, timeout=60,
                                env={"PATH": f"{bin_dir}:{os.environ['PATH']}"})
        assert not (tmp_path / ".assets-cache").exists()
        assert result.returncode == (0 if fetch_succeeds else 1)
        assert (tmp_path / "built").exists() is fetch_succeeds

    def test_app_never_answers_run_fails_without_printing_logs(self, tmp_path, job, branch, environment):
        result, calls = _run_gate(tmp_path, job, answers_on_attempt=None)

        assert result.returncode != 0
        assert len(calls) == 40
        assert all(ENDPOINT in call and "-sf" in call for call in calls)
        assert "PS web-app-1 Restarting" in result.stdout
        assert "DEPLOY FAILED" in result.stdout
        assert "LOGS" not in result.stdout + result.stderr
        for leak in LEAKS + ["Vault is sealed"]:
            assert leak not in result.stdout + result.stderr

    def test_app_answers_run_succeeds_without_logs(self, tmp_path, job, branch, environment):
        result, calls = _run_gate(tmp_path, job, answers_on_attempt=7)

        assert result.returncode == 0, result.stdout + result.stderr
        assert len(calls) == 7
        assert "PS web-app-1 Restarting" in result.stdout
        assert "Health gate passed" in result.stdout
        assert "LOGS" not in result.stdout + result.stderr
        assert "Vault is sealed" not in result.stdout

    def test_a_failed_build_stops_the_script(self, job, branch, environment):
        assert _scripts()[job].splitlines()[0].startswith("set -e")
        assert "docker compose logs" not in "\n".join(
            l for l in _scripts()[job].splitlines() if not l.strip().startswith("echo"))


def test_gate_endpoint_exists_without_auth():
    """The gate needs a route that answers 200 with no token and no database."""
    import inspect
    from application.web.endpoints import wellknown

    paths = {wellknown.router_v1.prefix + route.path.removeprefix(wellknown.router_v1.prefix)
             for route in wellknown.router_v1.routes}
    assert "/.well-known/apple-app-site-association" in paths
    assert ENDPOINT.endswith("/.well-known/apple-app-site-association")
    assert "Security(" not in inspect.getsource(wellknown.apple)
    assert "- \"127.0.0.1:15001:5001\"" in open(os.path.join(os.path.dirname(__file__), "..", "docker-compose.yml")).read()


def test_the_image_takes_no_vault_setting_at_build_time():
    text = open(os.path.join(os.path.dirname(__file__), "..", "docker", "app.Dockerfile"), encoding="utf-8").read()
    assert not re.search(r"^(ARG|ENV)\s+VAULT_", text, flags=re.M)


def test_no_build_takes_a_git_token():
    """duality-config is public: no build needs a token, as a build argument or a secret."""
    root = os.path.join(os.path.dirname(__file__), "..")
    for name in (os.path.join("docker", "app.Dockerfile"), "docker-compose.yml", os.path.join("selfhost", "compose.yml"),
                 os.path.join(".github", "workflows", "main.yml")):
        text = open(os.path.join(root, name), encoding="utf-8").read()
        assert "GIT_TOKEN" not in text and "git_token" not in text, name


def test_only_nginx_is_published_beyond_the_machine():
    """The apps are reached through nginx; their own ports answer on loopback only (the health gate)."""
    text = open(os.path.join(os.path.dirname(__file__), "..", "docker-compose.yml"), encoding="utf-8").read()
    published = re.findall(r'^\s+- "((?:[\d.]+:)?\d+:\d+)"$', text, flags=re.M)
    assert published == ["15000:8080"] + [f"127.0.0.1:1500{n}:5001" for n in range(1, 5)]


def test_every_app_service_gets_vault_from_its_environment():
    text = open(os.path.join(os.path.dirname(__file__), "..", "docker-compose.yml"), encoding="utf-8").read()
    services = re.findall(r"dockerfile: docker/app\.Dockerfile", text)
    assert len(services) == 7
    assert text.count("VAULT_TOKEN: ${VAULT_TOKEN:-}") == len(services)
    assert text.count("VAULT_URL: ${VAULT_URL:-}") == len(services)


def test_every_app_service_gets_the_catalogue_directory_from_its_environment():
    text = open(os.path.join(os.path.dirname(__file__), "..", "docker-compose.yml"), encoding="utf-8").read()
    services = re.findall(r"dockerfile: docker/app\.Dockerfile", text)
    assert text.count("DUALITY_CONFIG_CATALOG: ${DUALITY_CONFIG_CATALOG:-}") == len(services)
