from __future__ import annotations

import asyncio
import logging
from datetime import UTC, datetime, timedelta

from app.tasks.celery_app import celery_app

logger = logging.getLogger(__name__)
MIN_INTERVAL = timedelta(minutes=30)
_last_run: datetime | None = None


@celery_app.task(name="app.tasks.sync_stats.sync_stats")
def sync_stats() -> dict:
    return asyncio.run(_sync_stats_async())


async def _sync_stats_async() -> dict:
    global _last_run
    now = datetime.now(UTC)
    if _last_run and now - _last_run < MIN_INTERVAL:
        return {"skipped": True}
    # Provider integration lands with stats feed credentials; stub keeps beat schedule green
    logger.info("sync_stats tick at %s", now.isoformat())
    _last_run = now
    return {"synced": 0}
