from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_league_context, require_league_member
from app.core.exceptions import NotFoundError
from app.core.league_context import LeagueContext
from app.db.session import get_db
from app.engines.base import Roster
from app.models.user import User
from app.schemas.api import AnalysisResponse, RosterPlayerOut, RosterResponse
from app.services.league_sync import get_team_roster_view
from app.services.roster_views import analyze_with_league, build_roster_player_views

router = APIRouter(tags=["rosters"])


@router.get(
    "/leagues/{league_id}/teams/{team_id}/roster",
    response_model=RosterResponse,
)
async def get_roster(
    league_id: str,
    team_id: str,
    ctx: LeagueContext = Depends(get_league_context),
    db: AsyncSession = Depends(get_db),
) -> RosterResponse:
    try:
        roster, rows, _cfg = await get_team_roster_view(
            db,
            UUID(league_id),
            UUID(team_id),
            week=ctx.season.current_week,
            season=ctx.season.current_season,
        )
    except NotFoundError as exc:
        # Fall back to latest snapshot
        try:
            roster, rows, _cfg = await get_team_roster_view(db, UUID(league_id), UUID(team_id))
        except NotFoundError as exc2:
            raise HTTPException(status_code=404, detail=str(exc2)) from exc

    views = await build_roster_player_views(db, ctx, roster, rows)
    from app.scoring.positional_value import (
        handcuff_player_ids,
        player_asset_score,
        player_letter_grade,
    )

    cuff_ids = handcuff_player_ids(views)
    return RosterResponse(
        team_id=team_id,
        week=roster.week,
        season=roster.season,
        config_version_id=ctx.config_version_id,
        players=[
            RosterPlayerOut(
                player_id=v.player_id,
                full_name=v.full_name,
                position=v.position,
                slot=v.slot,
                status=v.status,
                bye_week=v.bye_week,
                projected_points=v.projected_points,
                grade=player_letter_grade(ctx, v, handcuff=v.player_id in cuff_ids),
                asset_score=player_asset_score(ctx, v, handcuff=v.player_id in cuff_ids),
            )
            for v in views
        ],
    )


@router.get(
    "/leagues/{league_id}/teams/{team_id}/analysis",
    response_model=AnalysisResponse,
)
async def analyze_team(
    league_id: str,
    team_id: str,
    ctx: LeagueContext = Depends(get_league_context),
    db: AsyncSession = Depends(get_db),
    _: User = Depends(require_league_member),
) -> AnalysisResponse:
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
    data = await analyze_with_league(db, ctx, league_id, roster)
    mode = data.get("grade_mode") or ctx.keeper_dynasty.format
    horizon = "dynasty outlook" if mode == "dynasty" else "this season"
    weak = [
        f"{pos} ({g.get('grade')})"
        for pos, g in (data.get("grades") or {}).items()
        if g.get("grade") in ("D", "F")
    ]
    summary = (
        f"Weak spots ({horizon}): {', '.join(weak)}."
        if weak
        else f"Team looks balanced across positions for {horizon}."
    )
    return AnalysisResponse(
        config_version_id=ctx.config_version_id,
        summary=summary,
        grades=data.get("grades", {}),
        bye_collisions=data.get("bye_collisions", []),
        injury_flags=data.get("injury_flags", []),
    )
