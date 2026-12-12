import json
import asyncio
import clickhouse_connect
from pytz import UTC
from uuid import UUID
from datetime import datetime
from redis.asyncio import Redis
from redis.exceptions import ResponseError
from model.vpn.server import VPNServer, VPNProtocol
from model.repr.data import convert_size_readable
from usecases.storage.shortcuts import get_server_storage
from sdk.repository.mongo.query_builder import AndQueryUnit, QueryBuilder
from sdk.utils import fire_and_forget
from usecases.storage.shortcuts import redis_stream
from settings import Settings
from tasks.vpn_management.traffic_monitor import DualityXrayNodeMonitor, TrafficDataStream
from adapters.status import get_status_service
from interfaces import UserTrafficInterface
from interfaces.vpn import AccessPoolInterface
from usecases.api.subscription.telegram_stars.grant import SWEEP_AFTER, GrantStarsPaymentUseCase
from usecases.storage.lock import DMELock
import logging

logger = logging.getLogger("TrafficHeartbeat")


GROUP_NAME = "heartbeat_consumer_group"
CONSUMER_NAME = "default_consumer"
# Longest one pass of the Telegram Stars sweep may take, seconds.
STARS_SWEEP_TIMEOUT = 120


class TrafficHeartBeat:

    def __init__(
            self,
            control_enabled: bool,
            interval: bool,
            traffic_log_enabled: bool
    ):
        self.clickhouse = None
        self.is_clickhouse_available = False

        self.control_enabled: bool = control_enabled
        self.interval: bool = interval
        self.server_storage = get_server_storage()
        self.traffic_log_enabled = traffic_log_enabled
        fire_and_forget(self.clickhouse_reconnect_worker())
        self.log_queue = asyncio.Queue()

    async def clickhouse_reconnect_worker(self):
        retry_delay = 5
        max_delay = 300

        while True:
            if not self.is_clickhouse_available:
                try:
                    logger.info("[ClickHouse] Attempting reconnection...")
                    new_client = clickhouse_connect.get_client(
                        **Settings.CLICKHOUSE_DATABASE,
                        database='staging' if Settings.ENVIRONMENT != "production" else "production",
                    )
                    new_client.ping()
                    old_client = self.clickhouse
                    self.clickhouse = new_client
                    if old_client:
                        try:
                            old_client.close()
                        except Exception:
                            pass
                    self.is_clickhouse_available = True
                    logger.info("[ClickHouse] Reconnected successfully.")
                    retry_delay = 5  # backoff
                except Exception as e:
                    logger.warning(f"[ClickHouse] Reconnection failed: {e}")
                    await asyncio.sleep(retry_delay)
                    retry_delay = min(retry_delay * 2, max_delay)
            await asyncio.sleep(10)

    async def tick_traffic(self):
        if not any((self.control_enabled, self.traffic_log_enabled)):
            return "skipped"

        q = AndQueryUnit()
        q.add(QueryBuilder({"protocol": VPNProtocol.xray_duality.value}))
        try:
            statuses = await get_status_service().server_statuses()
            q.add(QueryBuilder({"uuid": {"$in": [
                str(status.server_id) for status in statuses
            ]}}))
        except Exception:
            q.add(QueryBuilder({"is_deployed": True}))

        try:
            servers: list[VPNServer] = await self.server_storage.list(q)
            scrapers: list[DualityXrayNodeMonitor] = [DualityXrayNodeMonitor(s) for s in servers]
        except Exception:
            return "skipped"

        for scraper in scrapers:
            fire_and_forget(scraper.do_work(), name=f"scraper:{scraper.adapter.server.uuid}", timeout=30)
        return None

    async def tick_reset(self):
        if not self.control_enabled:
            return "skipped"
        due_time: datetime = datetime.now(UTC)
        users_due: list[UUID] = await UserTrafficInterface.get_users_reset_due(due_time)
        if not users_due:
            return "skipped"
        reset_tasks = []
        for due_user in users_due:
            reset_tasks.append(UserTrafficInterface(user_id=due_user).process_scheduled_reset())
        await asyncio.gather(*reset_tasks, return_exceptions=True)
        return None

    async def tick_pool(self):
        """Replenish access pools for all servers if enabled."""
        if not Settings.ACCESS_POOL_ENABLED:
            return "skipped"

        q = AndQueryUnit()
        q.add(QueryBuilder({
            "protocol": VPNProtocol.xray_duality.value,
            "is_deployed": True
        }))

        try:
            servers: list[VPNServer] = await self.server_storage.list(q)
        except Exception as e:
            logger.error(f"Failed to get servers for pool replenishment: {e}")
            return "error"

        async def replenish_server(server: VPNServer) -> int:
            """Replenish single server pool, returns provisioned count."""
            try:
                pool_interface = AccessPoolInterface(server)
                pool_size = await pool_interface.get_pool_size()

                if pool_size < Settings.ACCESS_POOL_MIN_SIZE:
                    provisioned = await pool_interface.ensure_pool_level(Settings.ACCESS_POOL_DEFAULT_SIZE)
                    if provisioned > 0:
                        logger.info(
                            f"Pool replenished for server {server.uuid}: +{provisioned} "
                            f"(was {pool_size}, now {pool_size + provisioned})"
                        )
                    return provisioned
                return 0
            except Exception as e:
                logger.error(f"Failed to replenish pool for server {server.uuid}: {e}")
                return 0

        results = await asyncio.gather(
            *[replenish_server(server) for server in servers],
            return_exceptions=True
        )

        total_provisioned = sum(r for r in results if isinstance(r, int))

        if total_provisioned > 0:
            logger.info(f"Pool tick complete: provisioned {total_provisioned} accesses total")

        return "ok"

    async def tick_telegram_stars(self):
        """
        Register in Adapty the Telegram Stars charges the webhook could not. Not
        gated by the traffic switches; started in the background so that a slow
        Adapty never delays the traffic ticks; one pass at a time across all
        heartbeat processes.
        """
        fire_and_forget(self.sweep_telegram_stars(), name="telegram_stars", timeout=STARS_SWEEP_TIMEOUT)
        return None

    @staticmethod
    async def sweep_telegram_stars():
        lock = DMELock.create_lock(resource="telegramStars:sweep", timeout=STARS_SWEEP_TIMEOUT, blocking=False)
        if not await lock.acquire():
            return
        try:
            counts: dict[str, int] = await GrantStarsPaymentUseCase.settle_pending(SWEEP_AFTER)
            if counts:
                logger.info(f"Telegram Stars sweep: {counts}")
        finally:
            try:
                await lock.release()
            except Exception:   # noqa
                # The pass outlived the lock; it expired by itself.
                pass

    async def log_data(self, events: list[TrafficDataStream]):
        if not events:
            return

        if not self.is_clickhouse_available:
            return

        data = [
            [
                str(event.server_id),
                str(event.duality_user),
                event.payload.diff_uplink,
                event.payload.diff_downlink
            ]
            for event in events
        ]

        try:
            await asyncio.to_thread(
                lambda: self.clickhouse.insert(
                    table='traffic_events',
                    data=data,
                    column_names=['server_id', 'duality_id', 'uplink', 'downlink'],
                )
            )
        except Exception as e:
            logger.warning(f"ClickHouse insert failed: {e}. Forcing reconnect.")
            self.is_clickhouse_available = False

    async def log_worker(self, batch_size: int = 1000, flush_interval: int = 2):
        batch = []
        last_flush = asyncio.get_event_loop().time()

        while True:
            try:
                event = await asyncio.wait_for(self.log_queue.get(), timeout=flush_interval)
                batch.append(event)
            except asyncio.TimeoutError:
                pass

            now = asyncio.get_event_loop().time()
            if len(batch) >= batch_size or (now - last_flush) >= flush_interval:
                if batch:
                    try:
                        await self.log_data(batch)
                    except Exception as e:
                        logger.warning(f"Failed to write traffic log batch to clickhouse: {e}")
                    batch.clear()
                    last_flush = now

    async def process(self, event: TrafficDataStream):
        # Always log to ClickHouse (both bridge and non-bridge traffic)
        if self.traffic_log_enabled:
            await self.log_queue.put(event)
        if not self.control_enabled:
            return

        # Skip user limit enforcement for bridge traffic
        if event.is_bridge:
            if Settings.DEBUG:
                logger.debug(
                    "Bridge traffic (not counted): server=%s down=%s up=%s",
                    event.server_id,
                    convert_size_readable(event.payload.diff_downlink),
                    convert_size_readable(event.payload.diff_uplink)
                )
            return

        traffic_interface: UserTrafficInterface = UserTrafficInterface(
            user_id=event.duality_user
        )
        total_usage: int = await traffic_interface.update_usage(
            uplink=event.payload.diff_uplink,
            downlink=event.payload.diff_downlink
        )

        if Settings.DEBUG:
            logger.debug(
                "Traffic update: server=%s total=%s down=%s up=%s",
                event.server_id,
                convert_size_readable(total_usage),
                convert_size_readable(event.payload.diff_downlink),
                convert_size_readable(event.payload.diff_uplink)
            )

        if not await traffic_interface.exceeded(total_usage):
            return
        if await traffic_interface.is_suspended():
            return
        fire_and_forget(traffic_interface.suspend(check_fallback=True))

    @classmethod
    async def ensure_group_exists(cls, r: Redis):
        try:
            await r.xgroup_create(DualityXrayNodeMonitor.STREAM_NAME, GROUP_NAME, id='0', mkstream=True)
        except ResponseError as e:
            if "BUSYGROUP" not in str(e):
                raise

    async def beat(self):
        while True:
            try:
                await asyncio.gather(*[
                    self.tick_traffic(),
                    self.tick_reset(),
                    self.tick_pool(),
                    self.tick_telegram_stars(),
                ])
            except Exception as e:
                logger.fatal(f"Servers heartbeat tick failed: {e}")
            await asyncio.sleep(self.interval)

    async def consume_stream(self):
        stream_conn = redis_stream()
        retry_delay = 1
        max_delay = 60
        while True:
            try:
                events = await stream_conn.xreadgroup(
                    groupname=GROUP_NAME,
                    consumername=CONSUMER_NAME,
                    streams={DualityXrayNodeMonitor.STREAM_NAME: '>'},
                    count=None,
                    block=1000
                )
                retry_delay = 1
                for _, messages in events:
                    for message_id, data in messages:
                        raw_data = data['data'.encode('utf-8')]
                        try:
                            traffic_piece = TrafficDataStream.model_validate(json.loads(raw_data))
                            await self.process(traffic_piece)
                        except Exception as e:
                            logger.warning(f"Failed to process stream message {message_id}: {e}")
                        await stream_conn.xack(DualityXrayNodeMonitor.STREAM_NAME, GROUP_NAME, message_id)
            except Exception as e:
                logger.warning(f"Stream consumer error: {e}. Reconnecting in {retry_delay}s...")
                await asyncio.sleep(retry_delay)
                retry_delay = min(retry_delay * 2, max_delay)
                try:
                    stream_conn = redis_stream()
                except Exception as reconnect_err:
                    logger.warning(f"Stream reconnection failed: {reconnect_err}")
