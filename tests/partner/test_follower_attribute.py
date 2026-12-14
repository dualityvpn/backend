"""
The follower discount on the Adapty profile: the custom attribute ``partner_follower_discount`` holds the percent while
the account holds the discount (``FollowerDiscountUseCase``) and is removed when it ends: at the first attributed
purchase, or just after the window. Written in the background, retried, never failing a code entry or a webhook.

Nothing here talks to Adapty or Redis: the client runs on an httpx MockTransport and the job queue is a recorder.
"""
import json
import logging
from contextlib import contextmanager
from datetime import datetime, timedelta
from typing import Iterator
from unittest.mock import AsyncMock, patch
from uuid import UUID, uuid4

import httpx
import pytest
from arq import Retry
from duality_config.catalog import InstalledConfig
from pydantic import ValidationError

from adapters.adapty.models import CustomAttributeValue, UpdateProfileRequest
from model.partner import PartnerAccount
from sdk.datetimes import as_utc
from sdk.event.exceptions import ObserverAlreadyRegistered
from sdk.usecase import ApplicationError
from tests.adapty.adapty_api_fakes import FakeAdapty
from tests.fakes.mongo import FakeDatabase
from tests.partner.partners import CAMPAIGN, NOT_A_PARTNER, NOW, entered_code, partner_terms, webhook, window
from tests.partner.test_follower_discount import follower_database
from tasks.adapty import follower_attribute as task_module
from tasks.adapty.follower_attribute import SyncFollowerAttributeEvent
from usecases.api.partner import follower_attribute
from usecases.api.partner.follower_attribute import (AFTER_WINDOW, FOLLOWER_ATTRIBUTE, SyncFollowerAttributeRequest,
                                                     SyncFollowerAttributeUseCase, request_follower_attribute_sync)
from usecases.api.partner.record_sale import RecordPartnerSaleUseCase

MODULE = "usecases.api.partner.follower_attribute"
NO_PROFILE = httpx.Response(404, json={"error_code": "profile_does_not_exist"})


def percent() -> int:
    return InstalledConfig.partners().follower_discount.percent


def written(request: httpx.Request) -> list[dict]:
    return json.loads(request.content)["custom_attributes"]


class ProfileOnce:
    """Adapty without a profile of the account until it is created (POST /profile/)."""

    def __init__(self):
        self.created = False

    def __call__(self, request: httpx.Request) -> httpx.Response:
        if request.method == "POST":
            self.created = True
        if request.method == "PATCH" and not self.created:
            return NO_PROFILE
        return httpx.Response(200, json={"data": {}})


@contextmanager
def adapty_writes(respond=None) -> Iterator[FakeAdapty]:
    """The Adapty client the sync writes with, on a fake transport."""
    fake = FakeAdapty(respond or (lambda request: httpx.Response(200, json={"data": {}})))
    with patch(f"{MODULE}.adapty_client", side_effect=fake.client):
        yield fake


@contextmanager
def clock(now: datetime) -> Iterator[None]:
    with patch(f"{MODULE}.datetime") as patched:
        patched.now.return_value = now
        yield


async def sync(user_id: UUID, now: datetime = NOW) -> tuple[AsyncMock, object]:
    """One run of the sync at ``now``: the recheck recorder and the response."""
    recheck = AsyncMock()
    with clock(now):
        response = await SyncFollowerAttributeUseCase(recheck=recheck).execute(
            SyncFollowerAttributeRequest(user_id=user_id))
    return recheck, response


def decided(database: FakeDatabase, user_id: UUID, entry_id: UUID) -> None:
    """The account's first paid purchase was attributed to the partner."""
    database[PartnerAccount.identity()].docs.append(PartnerAccount(
        user_id=user_id, campaign_id=CAMPAIGN, referral_record_id=entry_id,
        first_paid_at=NOW - timedelta(hours=1), first_transaction_id="tx-1").serialize())


# ---------------------------------------------------------------- the client

@pytest.mark.asyncio
class TestUpdateProfile:

    async def test_the_request_follows_the_server_side_api(self):
        fake = FakeAdapty()
        user_id = uuid4()
        request = UpdateProfileRequest(custom_attributes=[CustomAttributeValue(key=FOLLOWER_ATTRIBUTE, value=50)])

        assert await fake.client().update_profile(user_id, request) is True

        (sent,) = fake.requests
        assert (sent.method, str(sent.url)) == ("PATCH", "https://api.adapty.io/api/v2/server-side-api/profile/")
        assert sent.headers["authorization"] == "Api-Key secret_test_key"
        assert sent.headers["adapty-customer-user-id"] == str(user_id)
        assert json.loads(sent.content) == {"custom_attributes": [{"key": FOLLOWER_ATTRIBUTE, "value": 50.0}]}

    async def test_a_removal_sends_null(self):
        fake = FakeAdapty()
        request = UpdateProfileRequest(custom_attributes=[CustomAttributeValue(key=FOLLOWER_ATTRIBUTE, value=None)])

        await fake.client().update_profile(uuid4(), request)

        assert written(fake.requests[0]) == [{"key": FOLLOWER_ATTRIBUTE, "value": None}]

    async def test_no_profile_is_an_answer(self):
        fake = FakeAdapty(lambda request: NO_PROFILE)
        request = UpdateProfileRequest(custom_attributes=[CustomAttributeValue(key=FOLLOWER_ATTRIBUTE, value=None)])

        assert await fake.client().update_profile(uuid4(), request) is False

    @pytest.mark.parametrize("response,status", [
        (httpx.Response(401, json={}), 401),
        (httpx.Response(400, json={"error_code": "bad_request"}), 400),
        (httpx.Response(500, text="oops"), 500),
        (httpx.Response(200, text="not json"), 502),
    ])
    async def test_other_failures_are_raised(self, response, status):
        fake = FakeAdapty(lambda request: response)
        request = UpdateProfileRequest(custom_attributes=[CustomAttributeValue(key=FOLLOWER_ATTRIBUTE, value=1)])

        with pytest.raises(ApplicationError) as error:
            await fake.client().update_profile(uuid4(), request)
        assert error.value.status == status

    async def test_a_profile_with_a_number_attribute_is_read(self):
        """The attribute we write is a number; reading the profile back must not fail on it."""
        fake = FakeAdapty(lambda request: httpx.Response(200, json={"data": {
            "app_id": "a", "profile_id": "p", "total_revenue_usd": 0,
            "custom_attributes": [{"key": FOLLOWER_ATTRIBUTE, "value": 50.0}, {"key": "sport", "value": "yoga"}],
        }}))

        profile = await fake.client().profile(uuid4())

        assert [(a.key, a.value) for a in profile.custom_attributes] == [(FOLLOWER_ATTRIBUTE, 50.0), ("sport", "yoga")]


class TestAttributeModel:

    @pytest.mark.parametrize("key", ["x" * 31, "has space", ""])
    def test_a_key_adapty_refuses_is_refused_here(self, key):
        with pytest.raises(ValidationError):
            CustomAttributeValue(key=key, value=1)

    def test_an_update_writes_something(self):
        with pytest.raises(ValidationError):
            UpdateProfileRequest(custom_attributes=[])


# ---------------------------------------------------------------- the transitions

@pytest.mark.asyncio
class TestSync:

    async def test_a_code_entered_sets_the_percent_and_queues_the_removal_first(self):
        user_id = uuid4()
        order = []
        with follower_database() as database, adapty_writes(lambda request: order.append("write") or
                                                            httpx.Response(200, json={"data": {}})) as adapty:
            entry = entered_code(database, user_id, NOW - timedelta(days=1))
            recheck = AsyncMock(side_effect=lambda *args: order.append("recheck"))
            with clock(NOW):
                response = await SyncFollowerAttributeUseCase(recheck=recheck).execute(
                    SyncFollowerAttributeRequest(user_id=user_id))

        end = as_utc(entry.created_at) + window() + AFTER_WINDOW
        assert (response.value.percent, response.value.recheck_at) == (percent(), end)
        recheck.assert_awaited_once_with(user_id, end)
        assert order == ["recheck", "write"]
        (sent,) = adapty.requests
        assert sent.method == "PATCH" and written(sent) == [{"key": FOLLOWER_ATTRIBUTE, "value": float(percent())}]

    async def test_the_first_attributed_purchase_removes_it(self):
        user_id = uuid4()
        with follower_database() as database, adapty_writes() as adapty:
            entry = entered_code(database, user_id, NOW - timedelta(days=1))
            decided(database, user_id, entry.uuid)
            recheck, response = await sync(user_id)

        assert (response.value.percent, response.value.recheck_at) == (None, None)
        recheck.assert_not_awaited()
        assert written(adapty.requests[0]) == [{"key": FOLLOWER_ATTRIBUTE, "value": None}]

    async def test_just_after_the_window_it_is_removed(self):
        user_id = uuid4()
        with follower_database() as database, adapty_writes() as adapty:
            entry = entered_code(database, user_id, NOW - timedelta(days=1))
            recheck, response = await sync(user_id, now=as_utc(entry.created_at) + window() + AFTER_WINDOW)

        assert response.value.percent is None
        recheck.assert_not_awaited()
        assert written(adapty.requests[0]) == [{"key": FOLLOWER_ATTRIBUTE, "value": None}]

    async def test_a_new_code_in_the_window_keeps_it_and_moves_the_removal(self):
        user_id = uuid4()
        with follower_database() as database, adapty_writes() as adapty:
            first = entered_code(database, user_id, NOW - window() + timedelta(days=1))
            latest = entered_code(database, user_id, NOW - timedelta(days=1))
            recheck, _ = await sync(user_id, now=as_utc(first.created_at) + window() + AFTER_WINDOW)

        recheck.assert_awaited_once_with(user_id, as_utc(latest.created_at) + window() + AFTER_WINDOW)
        assert written(adapty.requests[0]) == [{"key": FOLLOWER_ATTRIBUTE, "value": float(percent())}]

    @pytest.mark.parametrize("state", ["no_code", "not_a_partner", "paid_before"])
    async def test_an_account_without_the_discount_has_it_removed(self, state):
        user_id = uuid4()
        with follower_database(revenue=None if state != "paid_before" else 2) as database, adapty_writes() as adapty:
            if state == "not_a_partner":
                entered_code(database, user_id, NOW - timedelta(days=1), campaign_id=NOT_A_PARTNER)
            if state == "paid_before":
                entered_code(database, user_id, NOW - timedelta(days=1))
            recheck, response = await sync(user_id)

        assert response.value.percent is None
        recheck.assert_not_awaited()
        assert written(adapty.requests[0]) == [{"key": FOLLOWER_ATTRIBUTE, "value": None}]

    async def test_a_set_on_an_account_without_a_profile_creates_it_and_writes_again(self):
        user_id = uuid4()
        with follower_database() as database, adapty_writes(ProfileOnce()) as adapty:
            entered_code(database, user_id, NOW - timedelta(days=1))
            await sync(user_id)

        assert [request.method for request in adapty.requests] == ["PATCH", "POST", "PATCH"]
        assert written(adapty.requests[2]) == [{"key": FOLLOWER_ATTRIBUTE, "value": float(percent())}]

    async def test_a_removal_on_an_account_without_a_profile_is_nothing_more(self):
        user_id = uuid4()
        with follower_database(), adapty_writes(lambda request: NO_PROFILE) as adapty:
            _, response = await sync(user_id)

        assert not response.has_errors()
        assert [request.method for request in adapty.requests] == ["PATCH"]

    async def test_a_profile_still_missing_after_creation_is_an_error(self):
        user_id = uuid4()
        with follower_database() as database, adapty_writes(
                lambda request: NO_PROFILE if request.method == "PATCH" else httpx.Response(200, json={})):
            entered_code(database, user_id, NOW - timedelta(days=1))
            _, response = await sync(user_id)

        assert response.get_error().status == 502

    async def test_an_adapty_failure_is_the_runs_error_for_the_retry(self):
        user_id = uuid4()
        with follower_database() as database, adapty_writes(lambda request: httpx.Response(503, text="down")):
            entered_code(database, user_id, NOW - timedelta(days=1))
            _, response = await sync(user_id)

        assert response.get_error().status == 503

    async def test_the_same_state_twice_writes_the_same_thing(self):
        user_id = uuid4()
        with follower_database() as database, adapty_writes() as adapty:
            entered_code(database, user_id, NOW - timedelta(days=1))
            first, _ = await sync(user_id)
            second, _ = await sync(user_id)

        assert first.await_args == second.await_args
        assert written(adapty.requests[0]) == written(adapty.requests[1])


# ---------------------------------------------------------------- what queues a run

@pytest.fixture
def queue(monkeypatch):
    """Replaces the arq queue: records the runs requested, with user-api able to write to Adapty."""
    recorder = AsyncMock()
    monkeypatch.setattr(SyncFollowerAttributeEvent, "raise_background", recorder)
    monkeypatch.setattr(follower_attribute, "follower_attribute_enabled", lambda: True)
    return recorder


@pytest.mark.asyncio
class TestRequest:

    async def test_a_request_queues_a_run_now(self, queue):
        user_id = uuid4()

        await request_follower_attribute_sync(user_id)

        queue.assert_awaited_once_with(user_id)

    async def test_without_a_follower_discount_in_the_catalogue_nothing_is_queued(self, queue):
        with partner_terms(follower_discount=None):
            await request_follower_attribute_sync(uuid4())

        queue.assert_not_awaited()

    async def test_without_the_adapty_key_nothing_is_queued(self, queue, monkeypatch):
        monkeypatch.setattr(follower_attribute, "follower_attribute_enabled", lambda: False)

        await request_follower_attribute_sync(uuid4())

        queue.assert_not_awaited()

    async def test_a_queue_failure_is_logged_and_not_raised(self, queue, caplog):
        queue.side_effect = ConnectionError("redis down")
        user_id = uuid4()

        with caplog.at_level(logging.WARNING):
            await request_follower_attribute_sync(user_id)

        assert f"Follower attribute of {user_id}: not queued (ConnectionError)" in caplog.text


@pytest.mark.asyncio
class TestTriggers:

    async def test_the_first_attributed_purchase_queues_a_run_once(self, queue):
        user_id = uuid4()
        with follower_database() as database:
            database.adapty.total_revenue_usd = 9.99
            entered_code(database, user_id, NOW - timedelta(days=1))
            with patch("usecases.api.partner.record_sale.adapty_client", return_value=database.adapty):
                purchase = webhook(user_id)
                await RecordPartnerSaleUseCase().execute(purchase)
                # The webhook again, then a renewal: the account is decided already.
                await RecordPartnerSaleUseCase().execute(purchase)
                await RecordPartnerSaleUseCase().execute(webhook(user_id, transaction_id="tx-2"))

        queue.assert_awaited_once_with(user_id)

    async def test_a_purchase_not_attributed_to_a_partner_queues_nothing(self, queue):
        user_id = uuid4()
        with follower_database() as database:
            database.adapty.total_revenue_usd = 9.99
            entered_code(database, user_id, NOW - timedelta(days=1), campaign_id=NOT_A_PARTNER)
            with patch("usecases.api.partner.record_sale.adapty_client", return_value=database.adapty):
                await RecordPartnerSaleUseCase().execute(webhook(user_id))

        queue.assert_not_awaited()


# ---------------------------------------------------------------- the job

class FakeScheduler:
    """The arq queue: records what is enqueued."""

    def __init__(self):
        self.jobs: list[tuple[tuple, dict]] = []

    async def enqueue_job(self, *args, **kwargs):
        self.jobs.append((args, kwargs))


@pytest.mark.asyncio
class TestJob:

    @pytest.fixture
    def scheduler(self, monkeypatch) -> FakeScheduler:
        fake = FakeScheduler()
        monkeypatch.setattr(task_module, "get_scheduler", AsyncMock(return_value=fake))
        return fake

    @pytest.fixture(autouse=True)
    def registered(self):
        try:
            task_module.register_sync_follower_attribute_event()
        except ObserverAlreadyRegistered:
            pass

    async def test_a_run_now_is_never_merged_with_another(self, scheduler):
        user_id = uuid4()

        await SyncFollowerAttributeEvent.raise_background(user_id)

        ((args, kwargs),) = scheduler.jobs
        assert args == ("SyncFollowerAttributeEvent.raise_event", {"user_id": str(user_id)})
        assert kwargs == {"_defer_by": timedelta(seconds=1)}

    async def test_a_run_at_the_end_of_a_window_is_one_job_per_account_and_moment(self, scheduler):
        user_id = uuid4()
        at = NOW + window()

        await SyncFollowerAttributeEvent.raise_background(user_id, at)

        ((_, kwargs),) = scheduler.jobs
        assert kwargs == {"_defer_until": at, "_job_id": f"follower-attribute:{user_id}:{int(at.timestamp())}"}

    async def test_a_run_writes_and_queues_the_end_of_the_window(self, scheduler, monkeypatch):
        monkeypatch.setattr(follower_attribute, "follower_attribute_enabled", lambda: True)
        user_id = uuid4()
        with follower_database() as database, adapty_writes() as adapty, clock(NOW):
            entry = entered_code(database, user_id, NOW - timedelta(days=1))
            await SyncFollowerAttributeEvent.raise_event({"job_try": 1}, {"user_id": str(user_id)})

        ((_, kwargs),) = scheduler.jobs
        assert kwargs["_defer_until"] == as_utc(entry.created_at) + window() + AFTER_WINDOW
        assert written(adapty.requests[0]) == [{"key": FOLLOWER_ATTRIBUTE, "value": float(percent())}]

    async def test_a_failed_run_is_retried_later(self, scheduler, monkeypatch, caplog):
        monkeypatch.setattr(follower_attribute, "follower_attribute_enabled", lambda: True)
        user_id = uuid4()
        with follower_database() as database, adapty_writes(lambda request: httpx.Response(503, text="down")):
            entered_code(database, user_id, NOW - timedelta(days=1))
            with caplog.at_level(logging.WARNING), pytest.raises(Retry) as retry:
                await SyncFollowerAttributeEvent.raise_event({"job_try": 2}, {"user_id": str(user_id)})

        assert retry.value.defer_score == 120 * 1000
        assert "attempt 2 of 4 failed (ApplicationError, status=503)" in caplog.text

    async def test_the_last_failed_attempt_alerts_and_ends(self, scheduler, monkeypatch):
        monkeypatch.setattr(follower_attribute, "follower_attribute_enabled", lambda: True)
        alert = AsyncMock()
        monkeypatch.setattr(task_module, "alert", alert)
        user_id = uuid4()
        with follower_database() as database, adapty_writes(lambda request: httpx.Response(503, text="down")):
            entered_code(database, user_id, NOW - timedelta(days=1))
            await SyncFollowerAttributeEvent.raise_event({"job_try": 4}, {"user_id": str(user_id)})

        assert alert.await_args.args[1] == "FOLLOWER_ATTRIBUTE_NOT_WRITTEN"
        assert alert.await_args.kwargs["user_id"] == user_id

    async def test_a_worker_without_the_adapty_key_writes_nothing(self, scheduler, monkeypatch, caplog):
        monkeypatch.setattr(follower_attribute, "follower_attribute_enabled", lambda: False)
        with adapty_writes() as adapty, caplog.at_level(logging.WARNING):
            await SyncFollowerAttributeEvent.raise_event({"job_try": 1}, {"user_id": str(uuid4())})

        assert adapty.requests == [] and scheduler.jobs == []
        assert "SKIPPED" in caplog.text
