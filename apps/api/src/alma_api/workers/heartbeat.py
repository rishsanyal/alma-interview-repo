"""Worker liveness signal.

Two reasons this exists, one immediate and one real:

1. ARQ refuses to start a worker with no registered task, and the email jobs do
   not arrive until chunk 5.
2. More importantly, nothing else in the system can tell whether the worker is
   alive. `docs/DESIGN.md` records "worker down" as survivable — jobs queue in
   Redis and drain on restart — but survivable is not the same as *noticed*. A
   key with a TTL shorter than the write interval means a stale or absent key
   is unambiguous evidence the worker is not running.

Chunk 10 surfaces this on /health/ready. Writing it here keeps that a reporting
change rather than a new mechanism.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

HEARTBEAT_KEY = "alma:worker:heartbeat"

# Comfortably longer than the one-minute cron interval, so a single slow tick
# does not read as an outage, but short enough that a genuinely dead worker is
# visible within a couple of minutes.
HEARTBEAT_TTL_SECONDS = 150


async def heartbeat(ctx: dict[str, Any]) -> str:
    """Record that the worker is alive, and when."""
    now = datetime.now(UTC).isoformat()
    await ctx["redis"].set(HEARTBEAT_KEY, now, ex=HEARTBEAT_TTL_SECONDS)
    return now
