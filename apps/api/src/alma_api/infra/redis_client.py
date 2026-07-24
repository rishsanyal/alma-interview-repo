"""Redis connection.

Redis does three jobs here (decisions 0003, 0004, 0010): the email job queue,
the refresh-token revocation list, and rate-limit counters.
"""

from __future__ import annotations

from redis.asyncio import Redis


def create_client(url: str) -> Redis:
    client: Redis = Redis.from_url(url, decode_responses=True)
    return client


async def ping(client: Redis) -> bool:
    return bool(await client.ping())
