"""
An Adapty profile for every account at registration.

Nothing here talks to Adapty: the client runs on an httpx MockTransport and the
job queue is replaced by a recorder.
"""
import asyncio
import json
import logging
import sys
import time
from contextlib import ExitStack
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import UUID

import httpx
import pytest
from arq import Retry


from adapters.adapty.client import AdaptyClient
from tests.adapty.adapty_api_fakes import FakeAdapty
from sdk.event.exceptions import ObserverAlreadyRegistered
from sdk.settings import SettingMetaclass
from sdk.usecase import ApplicationError
from settings import Settings
from tasks.adapty import ensure_profile as task_module
from tasks.adapty.ensure_profile import EnsureAdaptyProfileEvent
from usecases.api.auth.firebase_auth.identity import FirebaseIdentity
from usecases.api.auth.firebase_auth.request import FirebaseLoginRequest
from usecases.api.auth.firebase_auth.usecase import FirebaseLoginUseCase
from usecases.api.auth.signup.request import SignUpRequest
from usecases.api.auth.signup.usecase import SignUpUseCase
from usecases.api.subscription import adapty_profile


USER_ID = UUID("0b6f1e0a-58c1-4d39-9a53-2f6d7c1f9f10")


def _enable(monkeypatch, enabled=True, secret="secret_test_key"):
    """`enabled` is the value as Vault stores it: the real settings layer reads it."""
    monkeypatch.setattr(adapty_profile, "Settings", SettingMetaclass("Settings", (), dict(
        BOOLEAN_SETTINGS=Settings.BOOLEAN_SETTINGS,
        ADAPTY_PROFILE_SYNC_ENABLED=enabled, ADAPTY_SECRET_KEY=secret, ENVIRONMENT="production",
    )))


@pytest.fixture
def queue(monkeypatch):
    """Replaces the arq queue: records the payloads sign-up schedules."""
    recorder = AsyncMock()
    monkeypatch.setattr(EnsureAdaptyProfileEvent, "raise_background", recorder)
    return recorder


@pytest.fixture
def adapty(monkeypatch):
    """Fake Adapty behind every AdaptyClient the profile module creates."""
    fake = FakeAdapty()
    monkeypatch.setattr(adapty_profile, "AdaptyClient", lambda **kwargs: fake.client())
    try:
        task_module.register_ensure_adapty_profile_event()
    except ObserverAlreadyRegistered:
        pass
    return fake


# ---------------------------------------------------------------- the client

@pytest.mark.asyncio
class TestCreateProfile:

    async def test_request_follows_the_server_side_api(self):
        """
        https://adapty.io/docs/api-adapty/operations/createProfile marks
        `installation_meta` as required, with `device_id` required inside it.
        """
        fake = FakeAdapty()

        assert await fake.client().create_profile(USER_ID) is None

        (request,) = fake.requests
        assert request.method == "POST"
        assert str(request.url) == "https://api.adapty.io/api/v2/server-side-api/profile/"
        assert request.headers["authorization"] == "Api-Key secret_test_key"
        assert request.headers["adapty-customer-user-id"] == str(USER_ID)
        assert request.headers["adapty-platform"] == "web"
        assert request.headers["content-type"] == "application/json"
        assert json.loads(request.content) == {"installation_meta": {"device_id": str(USER_ID)}}

    async def test_existing_profile_is_a_plain_200(self):
        """The same 200 whether the profile was there or not. One request, no pre-read."""
        fake = FakeAdapty()
        await fake.client().create_profile(USER_ID)
        await fake.client().create_profile(USER_ID)
        assert [r.method for r in fake.requests] == ["POST", "POST"]

    @pytest.mark.parametrize("response", [
        httpx.Response(400, json={"errors": [{"errors": ["bad header"]}], "error_code": "bad_request"}),
        # These two used to be read as "already exists" by a guess on the body text.
        httpx.Response(400, json={"errors": [{"errors": ["Profile already exists"]}],
                                  "error_code": "profile_already_exists"}),
        httpx.Response(400, json={"errors": [{"errors": ["Profile does not exist"]}],
                                  "error_code": "profile_does_not_exist"}),
        httpx.Response(409, json={"errors": [{"errors": ["conflict"]}]}),
        httpx.Response(404, json={"error_code": "profile_does_not_exist"}),
        httpx.Response(401, json={"error_code": "not_authenticated"}),
        httpx.Response(500, text="oops"),
    ])
    async def test_anything_but_success_is_raised(self, response):
        fake = FakeAdapty(lambda request: response)
        with pytest.raises(ApplicationError) as error:
            await fake.client().create_profile(USER_ID)
        assert error.value.status == response.status_code

    async def test_non_json_success_body_is_a_failure(self):
        fake = FakeAdapty(lambda request: httpx.Response(200, text="<html>gateway</html>"))
        with pytest.raises(ApplicationError) as error:
            await fake.client().create_profile(USER_ID)
        assert error.value.status == 502

    async def test_adapty_unreachable_is_raised_as_unavailable(self):
        def down(request):
            raise httpx.ConnectTimeout("timed out", request=request)

        with pytest.raises(ApplicationError) as error:
            await FakeAdapty(down).client().create_profile(USER_ID)
        assert error.value.status == 503

    async def test_uses_a_short_timeout(self):
        client = AdaptyClient(secret_key="k")
        client._http_client = MagicMock()
        client._http_client.is_closed = False
        client._http_client.request = AsyncMock(return_value=httpx.Response(
            200, json={}, request=httpx.Request("POST", "https://api.adapty.io")
        ))
        await client.create_profile(USER_ID)
        assert client._http_client.request.await_args.kwargs["timeout"] == AdaptyClient.PROFILE_TIMEOUT == 5.0

    async def test_the_client_logs_no_error_for_a_failed_profile_call(self, caplog):
        """The caller reports the failure once; other Adapty calls keep their ERROR line."""
        fake = FakeAdapty(lambda request: httpx.Response(500, text="oops"))
        with caplog.at_level(logging.INFO):
            for call in (fake.client().create_profile, fake.client().find_profile):
                with pytest.raises(ApplicationError):
                    await call(USER_ID)
            assert [r for r in caplog.records if r.levelno >= logging.WARNING] == []
            with pytest.raises(ApplicationError):
                await fake.client()._make_request("POST", "/purchase/set/transaction/", payload={})
        assert [r.levelname for r in caplog.records if r.levelno >= logging.WARNING] == ["ERROR"]


@pytest.mark.asyncio
class TestReadProfile:

    async def test_request_matches_the_verified_live_call(self):
        fake = FakeAdapty()

        profile = await fake.client().find_profile(USER_ID)

        (request,) = fake.requests
        assert request.method == "GET"
        assert str(request.url) == "https://api.adapty.io/api/v2/server-side-api/profile/"
        assert request.headers["authorization"] == "Api-Key secret_test_key"
        assert request.headers["adapty-customer-user-id"] == str(USER_ID)
        assert request.headers["adapty-platform"] == "web"
        assert profile["customer_user_id"] == str(USER_ID)

    async def test_the_profile_is_read_typed(self):
        fake = FakeAdapty(lambda request: httpx.Response(200, json={"data": {
            "app_id": "a", "profile_id": "p", "customer_user_id": str(USER_ID), "total_revenue_usd": 14.98,
            "access_levels": [], "subscriptions": None, "non_subscriptions": None,
        }}))

        profile = await fake.client().profile(USER_ID)

        assert (profile.customer_user_id, profile.total_revenue_usd) == (str(USER_ID), 14.98)

    async def test_no_profile_is_none_typed_too(self):
        fake = FakeAdapty(lambda request: httpx.Response(404, json={"error_code": "profile_does_not_exist"}))

        assert await fake.client().profile(USER_ID) is None

    async def test_no_profile_is_an_answer_not_an_error(self, caplog):
        fake = FakeAdapty(lambda request: httpx.Response(404, json={"error_code": "profile_does_not_exist"}))
        with caplog.at_level(logging.WARNING):
            assert await fake.client().find_profile(USER_ID) is None
        assert caplog.records == []

    @pytest.mark.parametrize("response,status", [
        (httpx.Response(401, json={}), 401),
        (httpx.Response(403, json={}), 403),
        (httpx.Response(500, text="oops"), 500),
        (httpx.Response(200, text="not json"), 502),
        (httpx.Response(200, json=[]), 502),
        (httpx.Response(200, json={"profile_id": "p"}), 502),
        (httpx.Response(200, json={"data": None}), 502),
    ])
    async def test_real_errors_and_malformed_answers_are_raised(self, response, status):
        fake = FakeAdapty(lambda request: response)
        with pytest.raises(ApplicationError) as error:
            await fake.client().find_profile(USER_ID)
        assert error.value.status == status


class TestSetting:
    """How the stored value is read is tested with the settings layer: tests/sdk/test_settings.py."""

    @pytest.mark.parametrize("value,secret,enabled", [
        (True, "secret_test_key", True), ("true", "secret_test_key", True),
        (False, "secret_test_key", False), ("false", "secret_test_key", False),
        (True, "", False), ("true", "", False),
    ])
    def test_on_needs_the_switch_and_the_api_key(self, monkeypatch, value, secret, enabled):
        _enable(monkeypatch, enabled=value, secret=secret)
        assert adapty_profile.adapty_profile_sync_enabled() is enabled

    @pytest.mark.parametrize("stored", ["false", "0", "no", ""])
    def test_off_spellings_stay_off_when_the_settings_file_does_not_declare_the_switch(
            self, monkeypatch, stored):
        """The deploy branches carry their own src/settings.py."""
        monkeypatch.setattr(adapty_profile, "Settings", SettingMetaclass("Settings", (), dict(
            ADAPTY_PROFILE_SYNC_ENABLED=stored, ADAPTY_SECRET_KEY="secret_test_key")))
        assert adapty_profile.adapty_profile_sync_enabled() is False


# ---------------------------------------------------------------- sign-up paths

def _signup_request(email="new@example.com"):
    return SignUpRequest(email=email, password="Passw0rd!long", is_accepted_tos=True, is_accepted_privacy_policy=True)


async def _sign_up_by_email(existing_user=None, request=None):
    """Real SignUpUseCase with storage/mail/telegram replaced. Returns (response, user storage)."""
    user_storage = AsyncMock()
    with ExitStack() as stack:
        settings = stack.enter_context(patch("usecases.api.auth.signup.usecase.Settings"))
        settings.SIGNUP_ENABLED = True
        settings.TRAFFIC_DEFAULT_LIMIT_ENABLED = False
        stack.enter_context(patch("usecases.api.auth.signup.usecase.get_user_storage", return_value=user_storage))
        stack.enter_context(patch("usecases.api.auth.signup.usecase.cache_storage"))
        stack.enter_context(patch("usecases.api.auth.signup.usecase.SendEmailEvent"))
        stack.enter_context(patch("usecases.api.auth.signup.usecase.get_herald", return_value=AsyncMock()))
        stack.enter_context(patch("usecases.api.auth.base.get_session_storage", return_value=AsyncMock()))
        stack.enter_context(patch(
            "usecases.api.auth.base.BaseAuthUseCase.find_user_by_email", new=AsyncMock(return_value=existing_user)
        ))
        response = await SignUpUseCase().execute(request or _signup_request())
    return response, user_storage


async def _sign_up_by_firebase(found_by_uid=None, found_by_email=None):
    """Real FirebaseLoginUseCase (Google / Apple sign-in) with its collaborators replaced."""
    user_storage = AsyncMock()
    lock = AsyncMock()
    lock.owned.return_value = True
    lock.__aenter__.return_value = lock
    use_case = FirebaseLoginUseCase()
    with ExitStack() as stack:
        settings = stack.enter_context(patch("usecases.api.auth.firebase_auth.usecase.Settings"))
        settings.TRAFFIC_DEFAULT_LIMIT_ENABLED = False
        stack.enter_context(patch("usecases.api.auth.firebase_auth.usecase.get_user_storage", return_value=user_storage))
        stack.enter_context(patch("usecases.api.auth.firebase_auth.usecase.get_herald", return_value=AsyncMock()))
        dme_lock = stack.enter_context(patch("usecases.api.auth.firebase_auth.usecase.DMELock"))
        dme_lock.create_lock.return_value = lock
        stack.enter_context(patch("usecases.api.auth.base.get_session_storage", return_value=AsyncMock()))
        stack.enter_context(patch.object(
            use_case, "verify_token",
            AsyncMock(return_value=FirebaseIdentity(uid="fb_uid", email="g@example.com", email_verified=True)),
        ))
        stack.enter_context(patch.object(
            FirebaseLoginUseCase, "find_user_by_firebase_uid", AsyncMock(return_value=found_by_uid)
        ))
        stack.enter_context(patch.object(
            FirebaseLoginUseCase, "find_user_by_email", AsyncMock(return_value=found_by_email)
        ))
        response = await use_case.execute(FirebaseLoginRequest(id_token="token", fingerprint="fp"))
    return response, user_storage


SIGN_UP_PATHS = {"email": _sign_up_by_email, "firebase": _sign_up_by_firebase}


def _created_user_id(user_storage) -> UUID:
    user_storage.create.assert_awaited_once()
    return user_storage.create.await_args.args[0].uuid


@pytest.mark.asyncio
@pytest.mark.parametrize("path", sorted(SIGN_UP_PATHS))
class TestProfileAtRegistration:

    async def test_new_account_gets_a_profile(self, monkeypatch, queue, adapty, path):
        _enable(monkeypatch)

        response, user_storage = await SIGN_UP_PATHS[path]()

        assert not response.has_errors(), response.errors
        user_id = _created_user_id(user_storage)
        queue.assert_awaited_once()
        payload = queue.await_args.args[0]
        assert payload.user_id == user_id

        # The background worker then runs the queued job against (fake) Adapty.
        await EnsureAdaptyProfileEvent.raise_event({"job_try": 1}, payload.model_dump(mode="json"))
        assert adapty.user_ids == [str(user_id)]
        assert adapty.requests[0].headers["adapty-platform"] == "web"

    async def test_registration_does_not_call_adapty_itself(self, monkeypatch, queue, adapty, path):
        _enable(monkeypatch)
        await SIGN_UP_PATHS[path]()
        assert adapty.requests == []

    async def test_queue_down_registration_still_succeeds(self, monkeypatch, queue, adapty, path):
        _enable(monkeypatch)
        queue.side_effect = ConnectionError("redis is down")

        response, user_storage = await SIGN_UP_PATHS[path]()

        assert not response.has_errors(), response.errors
        assert response.value.access_token
        _created_user_id(user_storage)
        user_storage.delete.assert_not_called()

    async def test_profile_module_broken_registration_still_succeeds(self, monkeypatch, queue, adapty, path):
        """The import of the follow-up is inside the guard too."""
        _enable(monkeypatch)
        monkeypatch.setitem(sys.modules, "usecases.api.subscription.adapty_profile", None)

        response, user_storage = await SIGN_UP_PATHS[path]()

        assert not response.has_errors(), response.errors
        assert response.value.access_token
        _created_user_id(user_storage)
        queue.assert_not_called()

    async def test_queue_slow_registration_is_not_held_up(self, monkeypatch, queue, adapty, path):
        _enable(monkeypatch)
        monkeypatch.setattr(adapty_profile, "SCHEDULE_TIMEOUT_SECONDS", 0.05)

        async def hang(payload):
            await asyncio.sleep(30)

        queue.side_effect = hang
        started = time.monotonic()

        response, user_storage = await SIGN_UP_PATHS[path]()

        assert time.monotonic() - started < 5
        assert not response.has_errors(), response.errors
        _created_user_id(user_storage)

    @pytest.mark.parametrize("off", [False, "false", "0", "", None])
    async def test_setting_off_nothing_is_scheduled_or_called(self, monkeypatch, queue, adapty, path, off):
        _enable(monkeypatch, enabled=off)

        response, user_storage = await SIGN_UP_PATHS[path]()

        assert not response.has_errors(), response.errors
        _created_user_id(user_storage)
        queue.assert_not_called()
        assert adapty.requests == []

    async def test_default_setting_is_off(self, queue, adapty, path):
        assert Settings.ADAPTY_PROFILE_SYNC_ENABLED is False
        await SIGN_UP_PATHS[path]()
        queue.assert_not_called()


@pytest.mark.asyncio
class TestOnlyNewAccounts:

    async def test_email_sign_up_with_an_existing_account_schedules_nothing(self, monkeypatch, queue):
        from model.account import UserAccount
        _enable(monkeypatch)
        existing = UserAccount.new(
            email="new@example.com", plain_password="Passw0rd!long", is_accepted_tos=True,
            is_accepted_privacy_policy=True, must_complete_challenge=False,
        )
        response, user_storage = await _sign_up_by_email(existing_user=existing)
        assert not response.has_errors()
        user_storage.create.assert_not_awaited()
        queue.assert_not_called()

    @pytest.mark.parametrize("found", ["found_by_uid", "found_by_email"])
    async def test_firebase_login_of_an_existing_account_schedules_nothing(self, monkeypatch, queue, found):
        from model.account import UserAccount
        _enable(monkeypatch)
        existing = UserAccount.new(
            email="g@example.com", plain_password="Passw0rd!long", is_accepted_tos=True,
            is_accepted_privacy_policy=True, must_complete_challenge=False,
        )
        response, user_storage = await _sign_up_by_firebase(**{found: existing})
        assert not response.has_errors()
        user_storage.create.assert_not_awaited()
        queue.assert_not_called()


# ---------------------------------------------------------------- the background job

@pytest.mark.asyncio
class TestBackgroundJob:

    async def test_adapty_down_job_is_retried_later(self, monkeypatch, adapty):
        _enable(monkeypatch)
        adapty.respond = lambda request: httpx.Response(503, text="down")

        with pytest.raises(Retry) as retry:
            await EnsureAdaptyProfileEvent.raise_event({"job_try": 2}, {"user_id": str(USER_ID)})

        assert retry.value.defer_score == 2 * task_module.RETRY_DEFER_SECONDS * 1000

    async def test_a_failed_attempt_is_logged_once_as_a_warning(self, monkeypatch, adapty, caplog):
        _enable(monkeypatch)
        adapty.respond = lambda request: httpx.Response(503, text="down")

        with caplog.at_level(logging.DEBUG), pytest.raises(Retry):
            await EnsureAdaptyProfileEvent.raise_event({"job_try": 1}, {"user_id": str(USER_ID)})

        loud = [r for r in caplog.records if r.levelno >= logging.WARNING]
        assert [r.levelname for r in loud] == ["WARNING"]
        assert loud[0].getMessage() == (
            "adapty profile: attempt 1 of 4 failed (ApplicationError, status=503), "
            f"will retry in 60 seconds: user_id={USER_ID}"
        )

    async def test_retries_are_capped_well_below_the_worker_limit(self, monkeypatch, adapty, caplog):
        from application.background.bootstrap import WorkerSettings
        _enable(monkeypatch)
        adapty.respond = lambda request: httpx.Response(503, text="down")
        assert task_module.MAX_ATTEMPTS == 4 < WorkerSettings.max_tries

        with caplog.at_level(logging.DEBUG):
            for attempt in range(1, task_module.MAX_ATTEMPTS):
                with pytest.raises(Retry):
                    await EnsureAdaptyProfileEvent.raise_event({"job_try": attempt}, {"user_id": str(USER_ID)})
            # The last attempt ends the job: no Retry.
            await EnsureAdaptyProfileEvent.raise_event(
                {"job_try": task_module.MAX_ATTEMPTS}, {"user_id": str(USER_ID)}
            )

        assert len(adapty.requests) == task_module.MAX_ATTEMPTS
        loud = [r for r in caplog.records if r.levelno >= logging.WARNING]
        assert [r.levelname for r in loud] == ["WARNING"] * task_module.MAX_ATTEMPTS
        assert "attempt 4 of 4 failed" in loud[-1].getMessage() and "giving up" in loud[-1].getMessage()

    async def test_existing_profile_job_succeeds(self, monkeypatch, adapty):
        _enable(monkeypatch)
        await EnsureAdaptyProfileEvent.raise_event({"job_try": 1}, {"user_id": str(USER_ID)})
        assert adapty.user_ids == [str(USER_ID)]

    @pytest.mark.parametrize("off", [False, "false", "0", ""])
    async def test_setting_off_job_calls_nothing(self, monkeypatch, adapty, off):
        _enable(monkeypatch, enabled=off)
        await EnsureAdaptyProfileEvent.raise_event({"job_try": 1}, {"user_id": str(USER_ID)})
        assert adapty.requests == []

    @pytest.mark.parametrize("worker", [dict(enabled=False), dict(enabled="false"), dict(secret="")])
    async def test_worker_with_the_feature_off_says_the_job_was_skipped(self, monkeypatch, adapty, caplog, worker):
        """Web on, worker off: the job must not look like a created profile."""
        _enable(monkeypatch, **worker)

        with caplog.at_level(logging.INFO):
            await EnsureAdaptyProfileEvent.raise_event({"job_try": 1}, {"user_id": str(USER_ID)})

        assert adapty.requests == []
        (record,) = [r for r in caplog.records if r.name == task_module.logger.name]
        assert record.levelname == "WARNING"
        message = record.getMessage()
        assert "SKIPPED" in message and "the worker has the feature off" in message
        assert f"user_id={USER_ID}" in message

    async def test_no_api_key_job_calls_nothing(self, monkeypatch, adapty):
        _enable(monkeypatch, secret="")
        assert await adapty_profile.ensure_adapty_profile(USER_ID) is False
        assert adapty.requests == []

    async def test_job_is_registered_with_the_worker(self):
        import inspect
        from application.background import bootstrap
        source = inspect.getsource(bootstrap)
        assert "EnsureAdaptyProfileEvent.raise_event," in source
        assert EnsureAdaptyProfileEvent.raise_event.__qualname__ == "EnsureAdaptyProfileEvent.raise_event"

    async def test_one_pending_job_per_account(self, monkeypatch):
        scheduler = AsyncMock()
        monkeypatch.setattr(task_module, "get_scheduler", AsyncMock(return_value=scheduler))
        await EnsureAdaptyProfileEvent.raise_background(task_module.EnsureAdaptyProfilePayload(user_id=USER_ID))
        call = scheduler.enqueue_job.await_args
        assert call.args == ("EnsureAdaptyProfileEvent.raise_event", {"user_id": str(USER_ID)})
        assert call.kwargs["_job_id"] == f"adapty-profile:{USER_ID}"
