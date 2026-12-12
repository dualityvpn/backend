from enum import Enum


class AccessScopes(Enum):
    refresh_scope = "token.refresh"

    profile_read = "profile.read"
    profile_write = "profile.write"

    vpn = "vpn"
