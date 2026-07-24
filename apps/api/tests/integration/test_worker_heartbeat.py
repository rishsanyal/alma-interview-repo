from __future__ import annotations

import pytest
from redis.asyncio import Redis

from alma_api.workers.heartbeat import HEARTBEAT_KEY, HEARTBEAT_TTL_SECONDS, heartbeat

pytestmark = pytest.mark.integration


async def test_heartbeat_records_that_the_worker_is_alive(redis: Redis) -> None:
    written = await heartbeat({"redis": redis})

    assert await redis.get(HEARTBEAT_KEY) == written


async def test_heartbeat_expires_so_a_dead_worker_stops_looking_alive(redis: Redis) -> None:
    """The TTL is the whole mechanism.

    Without expiry the key would persist forever after the worker died, and the
    signal would say 'alive' indefinitely — worse than no signal at all.
    """
    await heartbeat({"redis": redis})

    ttl = await redis.ttl(HEARTBEAT_KEY)

    assert 0 < ttl <= HEARTBEAT_TTL_SECONDS


async def test_heartbeat_ttl_outlives_the_cron_interval(redis: Redis) -> None:
    """A single slow tick must not read as an outage."""
    one_minute = 60

    assert one_minute * 2 < HEARTBEAT_TTL_SECONDS
