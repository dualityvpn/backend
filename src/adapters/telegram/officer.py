from adapters.telegram.handlers.base import DualityTelegramOfficer, create_dispatcher  # noqa: F401
from adapters.telegram.handlers import (
    system_status,
    user_management,
    forwarded,
    traffic_report,
    user_report,
    server_admin,
    region_admin,
    voucher,
    partner,
)


# Create dispatcher and register all routers
dispatcher = create_dispatcher()
dispatcher.include_router(system_status.router)
dispatcher.include_router(user_management.router)
dispatcher.include_router(forwarded.router)
dispatcher.include_router(user_report.router)
dispatcher.include_router(traffic_report.router)
dispatcher.include_router(server_admin.router)
dispatcher.include_router(region_admin.router)
dispatcher.include_router(voucher.router)
dispatcher.include_router(partner.router)
