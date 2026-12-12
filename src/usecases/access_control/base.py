from typing import Protocol
from model.vpn.access import VPNAUserAccess
from model.vpn.server import VPNServer
from model.account import UserAccount
from sdk.usecase.use_case import BaseUseCase
from usecases.api.vpn.base import BaseVPNUseCase
from usecases.storage.shortcuts import get_session_storage, get_user_storage
from settings import Settings


class BaseVPNManagementUseCase(BaseVPNUseCase):
    pass


class VPNManagementProtocol(Protocol):

    async def issue_access(self, to: VPNServer, for_: UserAccount) -> VPNAUserAccess:
        ...

    async def revoke_access(self, for_: UserAccount, from_: VPNServer) -> VPNAUserAccess:
        ...

    async def health_check(self, server: VPNServer):
        ...
