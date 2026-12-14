# Python — Code Style (Duality VPN)

> How Python is written in this repository. When unsure, open the matching file in `src/` and copy its shape.

## Language & tooling

- Python **>=3.11**. Full type hints, modern syntax: `X | None`, `Self`, `list[...]`, `dict[...]`.
- Package manager **uv**: `uv sync --group dev`, `uv run pytest`. The application runs with
  `PYTHONPATH=src`; pytest gets `src` and the repository root from `pyproject.toml`.
- Import order: stdlib → third-party → local (`sdk.*`, `usecases.*`, `model.*`, then relative `.`).
- Lint honors `# noqa: <code>` (pep8-naming `N` codes are in use).

## Clients / adapters — `adapters/**/client.py`

- Explicit constructor args; **config injected by the caller** (a plain default like
  `environment: str = "production"` is fine; reading the env inside is not).
- Class-level constants: `BASE_URL`, `DEFAULT_TIMEOUT`, `TIMESTAMP_FORMAT`.
- **Async** I/O with a lazily-created, reused `httpx.AsyncClient`:

```python
class AdaptyClient:
    """Adapty Server API client."""

    BASE_URL = "https://api.adapty.io/api/v2/server-side-api"
    DEFAULT_TIMEOUT = 30.0

    def __init__(self, secret_key: str, environment: str = "production"):
        self.secret_key = secret_key
        self.logger = logging.getLogger(__name__)
        self._http_client: httpx.AsyncClient | None = None

    async def _get_client(self) -> httpx.AsyncClient:
        if self._http_client is None or self._http_client.is_closed:
            self._http_client = httpx.AsyncClient(timeout=self.DEFAULT_TIMEOUT)
        return self._http_client
```

- `self.logger = logging.getLogger(__name__)`. Class + method docstrings with an `Args:` block.
- Logs hold no personal data. Never in a log line or an `alert(...)` field: an e-mail address, a
  client IP address or network name, a Telegram id or username, a device or push token, a
  password, token, signature, code or link, a request body or a validation input. An account is
  named by its internal UUID only, and a line about a connection (config served, touch) does not
  name the account at all. Of an exception that can carry such data, log `type(e).__name__`.
  `tests/sdk/test_log_privacy.py` enforces the list.

## Use cases — `usecases/api/**` (the core business unit)

Typed Request/Response + `async __execute__`; raise `ApplicationError`, never return error dicts:

```python
class GetUserStatsRequest(BaseUseCaseRequest):
    user_id: UUID

class GetUserStatsResponse(BaseUseCaseResponseData):
    is_suspended: bool
    limit: int | None

class GetUserStatsUseCase(BaseUseCase):
    async def __execute__(self: Self, request: GetUserStatsRequest) -> BaseUseCaseResponse[GetUserStatsResponse]:
        user = await get_user_storage().get_single(spec=...)
        if not user:
            raise ApplicationError(status=404, message="User not found")
        return BaseUseCaseResponse(GetUserStatsResponse(...))
```

- Base classes from `sdk.usecase` / `sdk.usecase.use_case`.
- Data access via storage shortcuts + query builder (`get_user_storage()`, `AndQueryUnit`/
  `QueryBuilder`) — no raw DB calls inside the use case.

## Settings & secrets

- One `Settings` class per service via the Vault `SettingMetaclass` pattern
  (`sdk/settings/settings.py`): set `SERVICE_NAME` + `NAMESPACE`; secrets are pulled from Vault
  at import. `os.getenv` only for the Vault bootstrap (`VAULT_URL`/`VAULT_TOKEN`/`ENVIRONMENT`).
- No secrets in source. (The Firebase key currently inlined in `src/settings.py` is a known
  violation to move into Vault.)

## HTTP endpoints — `application/web/endpoints/**`

- `APIRouter(prefix="/v1/...")`; auth via `Depends(basic_auth)` / token getters; rate limit via
  `Depends(admin_rate_limiter)` where applicable.
- `response_model=APIResponse[...]`, return `RestApiInterface.make_response(response)`.
- Keep endpoints thin: build Request → call UseCase → return response.

## Tests

- `pytest`; files `test_*.py`, classes `Test*`, functions `test_*`; slow ones `@pytest.mark.slow`.
- No test edits `sys.path`: the application is imported as it runs (`from usecases…`) and
  test helpers as the `tests` package (`from tests.telegram.telegram_fakes import …`).
- No catalogue value is a literal in a test: a test picks a product by what it is
  (`tests/fakes/catalog.py`: `Catalogue.subscription("basic", 1)`, `STARS_PRODUCT`, ...) and reads
  its store ids, prices and Stars price from it, so the suite passes on any catalogue.
- Mock external I/O (`unittest.mock` AsyncMock/patch). Every bug fix ships a regression test
  (e.g. `tests/referral/test_unlimited_traffic_guard.py`).
