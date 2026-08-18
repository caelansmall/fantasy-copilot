from __future__ import annotations

import asyncio
import logging
from datetime import UTC, datetime, timedelta

from sqlalchemy import select

from app.db.session import AsyncSessionLocal
from app.models.player import Player
from app.models.roster import RosterPlayer
from app.providers.injury_provider import fetch_injury_updates
from app.tasks.celery_app import celery_app

logger = logging.getLogger(__name__)
MIN_INTERVAL = timedelta(minutes=5)
_last_run: datetime | None = None


@celery_app.task(name="app.tasks.poll_injuries.poll_injuries")
def poll_injuries() -> dict:
    return asyncio.run(_poll_async())


async def _poll_async() -> dict:
    global _last_run
    now = datetime.now(UTC)
    if _last_run and now - _last_run < MIN_INTERVAL:
        return {"skipped": True}

    updates = await fetch_injury_updates()
    changed = 0
    notifications: list[dict] = []
    async with AsyncSessionLocal() as db:
        for upd in updates:
            player = await db.scalar(
                select(Player).where(Player.full_name == upd.get("full_name"))
            )
            if player is None:
                continue
            new_status = upd.get("status")
            if not new_status or player.status == new_status:
                continue
            old = player.status
            player.status = new_status
            changed += 1
            # Notification stub if player is rostered anywhere
            rostered = await db.scalar(
                select(RosterPlayer).where(RosterPlayer.player_id == player.id).limit(1)
            )
            if rostered:
                notifications.append(
                    {
                        "player_id": str(player.id),
                        "name": player.full_name,
                        "old_status": old,
                        "new_status": new_status,
                        "roster_id": str(rostered.roster_id),
                        # stub channel — wire push later
                        "notify": "push_stub",
                    }
                )
                logger.info(
                    "INJURY_NOTIFY player=%s %s -> %s",
                    player.full_name,
                    old,
                    new_status,
                )
        await db.commit()
    _last_run = now
    return {"updated": changed, "notifications": notifications}
