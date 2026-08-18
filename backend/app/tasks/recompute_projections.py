from __future__ import annotations

import asyncio
import logging
from datetime import UTC, datetime, timedelta

from sqlalchemy import select

from app.db.session import AsyncSessionLocal
from app.models.player import Player
from app.models.projection import Projection
from app.tasks.celery_app import celery_app

logger = logging.getLogger(__name__)
MIN_INTERVAL = timedelta(minutes=30)
_last_run: datetime | None = None
MODEL_VERSION = "heuristic-v1"


@celery_app.task(name="app.tasks.recompute_projections.recompute_projections")
def recompute_projections(season: int | None = None, week: int | None = None) -> dict:
    return asyncio.run(_recompute_async(season, week))


async def _recompute_async(season: int | None, week: int | None) -> dict:
    global _last_run
    now = datetime.now(UTC)
    if _last_run and now - _last_run < MIN_INTERVAL:
        return {"skipped": True}

    season = season or now.year
    week = week or 1
    updated = 0
    async with AsyncSessionLocal() as db:
        players = (await db.scalars(select(Player))).all()
        for player in players:
            # Refresh from last known projection shape; bump generated_at
            existing = await db.scalar(
                select(Projection)
                .where(
                    Projection.player_id == player.id,
                    Projection.week == week,
                    Projection.season == season,
                )
                .order_by(Projection.generated_at.desc())
            )
            if existing is None:
                continue
            # Idempotent rewrite with same raw stats under current model version
            row = await db.scalar(
                select(Projection).where(
                    Projection.player_id == player.id,
                    Projection.week == week,
                    Projection.season == season,
                    Projection.model_version == MODEL_VERSION,
                )
            )
            if row is None:
                db.add(
                    Projection(
                        player_id=player.id,
                        week=week,
                        season=season,
                        model_version=MODEL_VERSION,
                        raw_projection=existing.raw_projection,
                        floor_json=existing.floor_json,
                        ceiling_json=existing.ceiling_json,
                    )
                )
            else:
                row.raw_projection = existing.raw_projection
                row.floor_json = existing.floor_json
                row.ceiling_json = existing.ceiling_json
                row.generated_at = now
            updated += 1
        await db.commit()
    _last_run = now
    logger.info("recompute_projections updated=%s", updated)
    return {"recomputed": updated, "model_version": MODEL_VERSION}
