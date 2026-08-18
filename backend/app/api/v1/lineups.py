from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_league_context
from app.core.exceptions import NotFoundError
from app.core.league_context import LeagueContext
from app.db.session import get_db
from app.engines.base import ExternalContext, Roster
from app.engines.lineup_optimizer import LineupOptimizer
from app.providers.stats_provider import DbPlayerStatsProvider, DbProjectionProvider
from app.schemas.api import LineupOptimizeResponse
from app.services.league_sync import get_team_roster_view
from app.services.roster_views import build_roster_player_views

router = APIRouter(tags=["lineups"])


@router.get(
    "/leagues/{league_id}/teams/{team_id}/lineup/optimize",
    response_model=LineupOptimizeResponse,
)
async def optimize_lineup(
    league_id: str,
    team_id: str,
    week: int | None = Query(default=None),
    mode: str = Query(default="expected_value", pattern="^(expected_value|floor|ceiling)$"),
    ctx: LeagueContext = Depends(get_league_context),
    db: AsyncSession = Depends(get_db),
) -> LineupOptimizeResponse:
    try:
        roster_model, rows, _ = await get_team_roster_view(
            db,
            UUID(league_id),
            UUID(team_id),
            week=week or ctx.season.current_week,
            season=ctx.season.current_season,
        )
    except NotFoundError:
        try:
            roster_model, rows, _ = await get_team_roster_view(db, UUID(league_id), UUID(team_id))
        except NotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    views = await build_roster_player_views(db, ctx, roster_model, rows)
    roster = Roster(
        team_id=team_id,
        week=roster_model.week,
        season=roster_model.season,
        players=views,
    )
    result = await LineupOptimizer().run(
        ctx,
        roster,
        DbPlayerStatsProvider(db),
        DbProjectionProvider(db, ctx.scoring),
        ExternalContext(),
        mode=mode,
    )
    return LineupOptimizeResponse(
        config_version_id=result.config_version_id,
        summary=result.summary,
        lineup=result.data.get("lineup", {}),
        next_best=result.data.get("next_best", {}),
        unused=result.data.get("unused", []),
        expected_points=float(result.data.get("expected_points", 0)),
        mode=mode,
        week=result.data.get("week"),
        changes=result.data.get("changes", []),
        current_points=result.data.get("current_points"),
        optimized_points=result.data.get("optimized_points"),
    )
