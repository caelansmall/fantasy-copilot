from __future__ import annotations

import asyncio
import logging
from datetime import UTC, datetime, timedelta

from sqlalchemy import select

from app.db.session import AsyncSessionLocal
from app.models.league import League
from app.tasks.celery_app import celery_app

logger = logging.getLogger(__name__)

# Idempotency window to avoid overlapping double-writes
MIN_INTERVAL = timedelta(minutes=10)
_last_run: datetime | None = None


@celery_app.task(name="app.tasks.sync_leagues.sync_leagues")
def sync_leagues() -> dict:
    return asyncio.run(_sync_leagues_async())


async def _sync_leagues_async() -> dict:
    global _last_run
    now = datetime.now(UTC)
    if _last_run and now - _last_run < MIN_INTERVAL:
        logger.info("Skipping sync_leagues; ran recently")
        return {"skipped": True}

    synced = 0
    async with AsyncSessionLocal() as db:
        leagues = (
            await db.scalars(select(League).where(League.platform == "sleeper"))
        ).all()
        for league in leagues:
            # Phase 1: refresh is handled via connect; scheduled sync logs intent
            logger.info("Would sync league %s (%s)", league.id, league.external_id)
            synced += 1
    _last_run = now
    return {"synced": synced}
