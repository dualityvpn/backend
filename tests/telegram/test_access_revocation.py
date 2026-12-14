"""Removing an account's credentials from the VPN nodes (bans, subscription URL rotation)."""
from contextlib import ExitStack, contextmanager
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from interfaces.vpn.access_revocation import UserAccessRevocation
from tests.telegram.telegram_fakes import make_access, make_server, telegram_user


class TestNodeRevocation:
    """UserAccessRevocation against fake storages and a fake node adapter."""

    @staticmethod
    @contextmanager
    def environment(access_list, servers, node_answers):
        """The access and server storages and the node adapter, faked; yields the access storage."""
        access_storage = MagicMock()
        access_storage.list = AsyncMock(return_value=access_list)
        access_storage.update_custom = AsyncMock()
        server_storage = MagicMock()
        server_storage.list = AsyncMock(return_value=servers)

        def adapter(server):
            instance = MagicMock()
            answer = node_answers[server.uuid]
            instance.revoke_access = AsyncMock(side_effect=answer if isinstance(answer, Exception) else None,
                                               return_value=answer)
            return instance

        module = "interfaces.vpn.access_revocation"
        with ExitStack() as stack:
            stack.enter_context(patch(f"{module}.get_vpn_access_storage", return_value=access_storage))
            stack.enter_context(patch(f"{module}.get_server_storage", return_value=server_storage))
            stack.enter_context(patch(f"{module}.VPNXRAYDualityAdapter", side_effect=lambda server: adapter(server)))
            yield access_storage

    @staticmethod
    def deactivated(access_storage) -> set:
        return {
            call.kwargs["spec"].build_query()["$and"][1]["server_id"]
            for call in access_storage.update_custom.await_args_list
        }

    @pytest.mark.asyncio
    async def test_an_access_is_kept_active_until_its_node_confirms(self):
        user = telegram_user()
        ok, refusing, unreachable = make_server(True), make_server(True), make_server(True)
        access = [make_access(user.uuid, s) for s in (ok, refusing, unreachable)]
        with self.environment(
            access, [ok, refusing, unreachable],
            {ok.uuid: True, refusing.uuid: False, unreachable.uuid: RuntimeError("timeout")},
        ) as access_storage:
            result = await UserAccessRevocation(user.uuid).revoke()

        assert result.revoked == 1
        assert result.failed == 2
        assert result.complete is False
        assert self.deactivated(access_storage) == {str(ok.uuid)}

    @pytest.mark.asyncio
    async def test_giving_up_marks_the_access_inactive_anyway(self):
        user = telegram_user()
        refusing = make_server(True)
        with self.environment(
            [make_access(user.uuid, refusing)], [refusing], {refusing.uuid: False}
        ) as access_storage:
            result = await UserAccessRevocation(user.uuid).revoke(forget_failed=True)
        assert result.failed == 1
        assert self.deactivated(access_storage) == {str(refusing.uuid)}

    @pytest.mark.asyncio
    async def test_all_credentials_are_revoked(self):
        user = telegram_user()
        free, premium = make_server(False), make_server(True)
        with self.environment(
            [make_access(user.uuid, free), make_access(user.uuid, premium)], [free, premium],
            {free.uuid: True, premium.uuid: True},
        ) as access_storage:
            result = await UserAccessRevocation(user.uuid).revoke()
        assert result.revoked == 2
        assert self.deactivated(access_storage) == {str(free.uuid), str(premium.uuid)}

    @pytest.mark.asyncio
    async def test_an_access_whose_server_record_is_gone_is_dropped(self):
        user = telegram_user()
        gone = make_server(True)
        with self.environment([make_access(user.uuid, gone)], [], {}) as access_storage:
            result = await UserAccessRevocation(user.uuid).revoke()
        assert (result.revoked, result.failed) == (1, 0)
        assert self.deactivated(access_storage) == {str(gone.uuid)}

    @pytest.mark.asyncio
    async def test_the_node_is_asked_to_remove_exactly_the_users_credential(self):
        user = telegram_user()
        premium = make_server(True)
        access = make_access(user.uuid, premium)
        with self.environment([access], [premium], {premium.uuid: True}) as access_storage:
            await UserAccessRevocation(user.uuid).revoke()
        query = access_storage.update_custom.await_args.kwargs["spec"].build_query()["$and"]
        assert {"user_id": str(user.uuid)} in query
        assert {"server.settings.user_id": str(access.server.settings.user_id)} in query

    @pytest.mark.asyncio
    async def test_a_ban_revokes_through_the_shared_implementation_without_waiting_for_nodes(self):
        from usecases.api.admin.users.ban import BanReason, BanUserRequest, BanUserUseCase
        from tests.telegram.telegram_fakes import FakeUserStorage
        from tests.fakes.locks import FakeLock
        user = telegram_user()
        revoker = MagicMock()
        revoker.return_value.revoke = AsyncMock()
        access_storage = MagicMock(update_custom=AsyncMock())
        with patch("usecases.api.admin.users.ban.get_user_storage", return_value=FakeUserStorage(existing=user)), \
                patch("usecases.api.admin.users.ban.get_vpn_access_storage", return_value=access_storage), \
                patch("usecases.api.admin.users.ban.DMELock", FakeLock.factory()), \
                patch("interfaces.vpn.access_revocation.UserAccessRevocation", revoker):
            response = await BanUserUseCase().execute(BanUserRequest(
                user_id=user.uuid, reason=BanReason.TRAFFIC_LIMIT, send_mail=False,
            ))
        assert response.value.success is True
        revoker.assert_called_once_with(user.uuid)
        revoker.return_value.revoke.assert_awaited_once_with(forget_failed=True)
        access_storage.update_custom.assert_awaited_once()
