from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user, get_league_context, require_league_member
from app.core.exceptions import NotFoundError
from app.core.league_context import LeagueContext
from app.db.session import get_db
from app.models.league import League
from app.models.team import Team
from app.models.user import User
from app.schemas.api import (
    ClaimTeamRequest,
    LeagueConfigResponse,
    LeagueConnectRequest,
    LeagueConnectResponse,
    LeagueSummary,
)
from app.schemas.league_config import ScoringConfig
from app.services.league_sync import claim_team, connect_sleeper_league
from app.services.platform_connect import connect_espn_league, connect_yahoo_league

router = APIRouter(prefix="/leagues", tags=["leagues"])


def _scoring_label_from_league(league: League, cfg_scoring: dict | None) -> str | None:
    if not cfg_scoring:
        return None
    try:
        scoring = ScoringConfig.model_validate(cfg_scoring)
    except Exception:
        return None
    rec = scoring.multipliers.get("rec")
    if rec == 0:
        return "Standard"
    if rec == 0.5:
        return "Half-PPR"
    if rec == 1.0:
        return "PPR"
    if rec is None:
        return "Custom"
    return f"{rec} PPR"


@router.get("", response_model=list[LeagueSummary])
async def list_leagues(
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> list[LeagueSummary]:
    teams = (await db.scalars(select(Team).where(Team.user_id == user.id))).all()
    if not teams:
        return []
    by_league = {t.league_id: t for t in teams}
    leagues = (
        await db.scalars(select(League).where(League.id.in_(by_league.keys())))
    ).all()
    out: list[LeagueSummary] = []
    for lg in leagues:
        my_team = by_league.get(lg.id)
        scoring_label = None
        if lg.active_config_version_id:
            from app.models.league import LeagueConfigVersion

            cfg = await db.get(LeagueConfigVersion, lg.active_config_version_id)
            if cfg:
                scoring_label = _scoring_label_from_league(lg, cfg.scoring_json)
        out.append(
            LeagueSummary(
                id=str(lg.id),
                platform=lg.platform,
                external_id=lg.external_id,
                name=lg.name,
                format=lg.format,
                config_version_id=str(lg.active_config_version_id)
                if lg.active_config_version_id
                else None,
                your_team_id=str(my_team.id) if my_team else None,
                your_team_name=my_team.name if my_team else None,
                scoring_label=scoring_label,
                is_demo=lg.platform == "manual",
            )
        )
    return out


@router.post("/connect", response_model=LeagueConnectResponse)
async def connect_league(
    body: LeagueConnectRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> LeagueConnectResponse:
    try:
        if body.platform == "sleeper":
            league, meta = await connect_sleeper_league(
                db,
                user,
                body.external_id_or_url,
                sleeper_username=body.sleeper_username,
            )
        elif body.platform == "espn":
            if not body.credential_id:
                raise ValueError("credential_id required for ESPN")
            league, meta = await connect_espn_league(
                db,
                user,
                body.external_id_or_url,
                credential_id=UUID(body.credential_id),
            )
        elif body.platform == "yahoo":
            if not body.credential_id:
                raise ValueError("credential_id required for Yahoo")
            league, meta = await connect_yahoo_league(
                db,
                user,
                body.external_id_or_url,
                credential_id=UUID(body.credential_id),
            )
        else:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Supported platforms: sleeper, espn, yahoo",
            )
    except HTTPException:
        raise
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(
            status_code=502, detail=f"Failed to sync league: {exc}"
        ) from exc

    return LeagueConnectResponse(
        id=str(league.id),
        platform=league.platform,
        external_id=league.external_id,
        name=league.name,
        format=league.format,
        config_version_id=str(league.active_config_version_id)
        if league.active_config_version_id
        else None,
        your_team_id=meta.get("your_team_id"),
        your_team_name=meta.get("your_team_name"),
        scoring_label=meta.get("scoring_label"),
        is_demo=False,
        sync=meta,
    )


@router.post("/{league_id}/claim-team", response_model=LeagueSummary)
async def claim_my_team(
    league_id: str,
    body: ClaimTeamRequest,
    user: User = Depends(require_league_member),
    db: AsyncSession = Depends(get_db),
) -> LeagueSummary:
    try:
        team = await claim_team(
            db, league_id=UUID(league_id), team_id=UUID(body.team_id), user=user
        )
    except NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc

    league = await db.get(League, UUID(league_id))
    if league is None:
        raise HTTPException(status_code=404, detail="League not found")
    return LeagueSummary(
        id=str(league.id),
        platform=league.platform,
        external_id=league.external_id,
        name=league.name,
        format=league.format,
        config_version_id=str(league.active_config_version_id)
        if league.active_config_version_id
        else None,
        your_team_id=str(team.id),
        your_team_name=team.name,
        is_demo=league.platform == "manual",
    )


@router.get("/{league_id}/config", response_model=LeagueConfigResponse)
async def get_config(
    league_id: str,
    ctx: LeagueContext = Depends(get_league_context),
) -> LeagueConfigResponse:
    return LeagueConfigResponse(
        config_version_id=ctx.config_version_id,
        scoring=ctx.scoring.model_dump(mode="json"),
        roster=ctx.roster.model_dump(mode="json"),
        waivers=ctx.waivers.model_dump(mode="json"),
        keeper_dynasty=ctx.keeper_dynasty.model_dump(mode="json"),
        season=ctx.season.model_dump(mode="json"),
    )


@router.get("/{league_id}/teams")
async def list_teams(
    league_id: str,
    user: User = Depends(require_league_member),
    db: AsyncSession = Depends(get_db),
) -> list[dict]:
    teams = (
        await db.scalars(select(Team).where(Team.league_id == UUID(league_id)))
    ).all()
    return [
        {
            "id": str(t.id),
            "name": t.name,
            "external_id": t.external_id,
            "user_id": str(t.user_id) if t.user_id else None,
            "is_yours": t.user_id == user.id,
        }
        for t in teams
    ]
