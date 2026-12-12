from uuid import UUID
from pydantic import BaseModel, Field


class TrafficData(BaseModel):
    uplink: int = Field(..., description="Total TX bytes")
    downlink: int = Field(..., description="Total RX bytes")

    diff_uplink: int = Field(0, description="TX diff since last time", exclude=True)
    diff_downlink: int = Field(0, description="RX diff since last time", exclude=True)
    is_updated: bool = Field(default=False, exclude=True)

    @classmethod
    def empty(cls) -> "TrafficData":
        return TrafficData(uplink=0, downlink=0)

    @property
    def total(self) -> int:
        return self.uplink + self.downlink

    @property
    def total_diff(self) -> int:
        return self.diff_uplink + self.diff_downlink

    def reset(self):
        self.uplink = 0
        self.downlink = 0

    @property
    def is_online(self) -> bool:
        return self.is_updated

    def update(self, uplink_diff: int, downlink_diff: int):
        if uplink_diff == 0 and downlink_diff == 0:
            self.is_updated = False
            return
        self.diff_uplink = uplink_diff
        self.diff_downlink = downlink_diff
        self.uplink += self.diff_uplink
        self.downlink += self.diff_downlink
        self.is_updated = True


class NetworkUsage(BaseModel):
    inbound: TrafficData
    users: dict[UUID, TrafficData]

    def update_usage(self, new_data: "NetworkUsage"):
        self.inbound.update(new_data.inbound.uplink, new_data.inbound.downlink)

        for user_id, user_data in new_data.users.items():
            if user_id in self.users:
                self.users[user_id].update(user_data.uplink, user_data.downlink)
            else:
                self.users[user_id] = TrafficData(uplink=user_data.uplink, downlink=user_data.downlink)

        for user_id, user_data in self.users.items():
            if user_id not in new_data.users:
                user_data.is_updated = False


class ServerUsage(BaseModel):
    server_id: UUID
    usage: NetworkUsage

    @classmethod
    def create(cls, server_id: UUID) -> "ServerUsage":
        return cls(
            server_id=server_id,
            usage=NetworkUsage(users=dict(), inbound=TrafficData(downlink=0, uplink=0))
        )

    @property
    def total(self) -> int:
        return self.usage.inbound.uplink + self.usage.inbound.downlink

    def update_usage(self, new_data: NetworkUsage):
        self.usage.update_usage(new_data)
