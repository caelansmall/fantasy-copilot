from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_league_context
from app.core.league_context import LeagueContext
from app.db.session import get_db
from app.engines.waiver_assistant import WaiverAssistant
from app.services.roster_views import load_team_roster, unrostered_candidates

router = APIRouter(tags=["waivers"])


@router.get("/leagues/{league_id}/teams/{team_id}/waivers/recommendations")
async def waiver_recommendations(
    league_id: str,
    team_id: str,
    remaining_faab: int | None = Query(default=None),
    ctx: LeagueContext = Depends(get_league_context),
    db: AsyncSession = Depends(get_db),
) -> dict:
    roster, _ = await load_team_roster(db, ctx, league_id, team_id)
    candidates = await unrostered_candidates(db, ctx, league_id)
    result = await WaiverAssistant().recommend(
        ctx,
        roster,
        candidates,
        remaining_faab=remaining_faab,
    )
    return {
        "config_version_id": result.config_version_id,
        "summary": result.summary,
        **result.data,
    }
