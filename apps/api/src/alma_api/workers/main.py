"""ARQ worker entrypoint.

Runs as a separate process from the API (decision 0004) so that a slow or
failing email transport can never delay — or fail — a lead submission.

Email dispatch arrives in chunk 5 and the periodic queue-drain sweep in chunk 8.
This module exists now so the process, its Redis wiring, and its place in
compose are established and testable before there is real work to run.
"""

from __future__ import annotations

from typing import Any

from arq import cron
from arq.connections import RedisSettings

from alma_api.config import get_settings
from alma_api.infra.email.senders import FilesystemEmailSender, InMemoryEmailSender
from alma_api.workers.email_jobs import send_attorney_notification, send_prospect_confirmation
from alma_api.workers.heartbeat import heartbeat


def _redis_settings() -> RedisSettings:
    return RedisSettings.from_dsn(get_settings().redis_url)


async def _on_startup(ctx: dict[str, Any]) -> None:
    """Builds the one `EmailSender` every job this worker runs will share —
    the `ctx["email_sender"]` convention documented in `email_jobs.py`.
    """
    settings = get_settings()
    ctx["email_sender"] = (
        InMemoryEmailSender()
        if settings.email_transport == "memory"
        else FilesystemEmailSender(settings.mail_root)
    )


class WorkerSettings:
    functions: list[Any] = [send_prospect_confirmation, send_attorney_notification]  # noqa: RUF012
    cron_jobs: list[Any] = [  # noqa: RUF012
        # Every minute at :00. The 5-minute queue-drain sweep (decision 0010)
        # joins this list once its Redis single-flight lock is built.
        cron(heartbeat, second=0, run_at_startup=True),
    ]
    on_startup = _on_startup
    redis_settings = _redis_settings()

    # Jobs must finish or fail loudly rather than hang forever.
    job_timeout = 60
    max_tries = 5
    keep_result = 3600
