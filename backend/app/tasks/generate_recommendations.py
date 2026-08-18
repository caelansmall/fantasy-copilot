from __future__ import annotations

import asyncio
import logging
from datetime import UTC, datetime, timedelta

from sqlalchemy import select

from app.core.league_context import LeagueContext
from app.db.session import AsyncSessionLocal
from app.models.team import Team
from app.services.decision_orchestrator import generate_next_moves
from app.tasks.celery_app import celery_app

logger = logging.getLogger(__name__)
MIN_INTERVAL = timedelta(minutes=20)
_last_run: datetime | None = None


@celery_app.task(name="app.tasks.generate_recommendations.generate_recommendations")
def generate_recommendations() -> dict:
    return asyncio.run(_run())


async def _run() -> dict:
    global _last_run
    now = datetime.now(UTC)
    if _last_run and now - _last_run < MIN_INTERVAL:
        return {"skipped": True}
    created = 0
    async with AsyncSessionLocal() as db:
        teams = (
            await db.scalars(select(Team).where(Team.user_id.is_not(None)))
        ).all()
        for team in teams:
            try:
                ctx = await LeagueContext.load(db, str(team.league_id))
                recs = await generate_next_moves(
                    db,
                    ctx,
                    league_id=str(team.league_id),
                    user_id=str(team.user_id),
                    team_id=str(team.id),
                    explain=False,
                )
                created += len(recs)
            except Exception:
                logger.exception("Recommendation generation failed for team %s", team.id)
    _last_run = now
    return {"created": created}
