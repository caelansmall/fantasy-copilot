from __future__ import annotations

from datetime import UTC, datetime
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_league_context, require_league_member
from app.core.league_context import LeagueContext
from app.db.session import get_db
from app.models.recommendation import Recommendation, RecommendationEvent
from app.models.team import Team
from app.models.user import User
from app.services.decision_orchestrator import generate_next_moves, serialize_recommendation

router = APIRouter(tags=["recommendations"])


class RecActionBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    note: str | None = None


async def _owned_rec(
    db: AsyncSession, rec_id: UUID, user: User, league_id: str
) -> Recommendation:
    rec = await db.get(Recommendation, rec_id)
    if rec is None or rec.user_id != user.id or str(rec.league_id) != league_id:
        raise HTTPException(status_code=404, detail="Recommendation not found")
    return rec


@router.get("/leagues/{league_id}/recommendations")
async def list_recommendations(
    league_id: str,
    refresh: bool = Query(default=False),
    user: User = Depends(require_league_member),
    ctx: LeagueContext = Depends(get_league_context),
    db: AsyncSession = Depends(get_db),
) -> dict:
    team = await db.scalar(
        select(Team).where(Team.league_id == UUID(league_id), Team.user_id == user.id)
    )
    if team is None:
        raise HTTPException(status_code=404, detail="No team claimed in this league")

    now = datetime.now(tz=UTC)
    rows = (
        await db.scalars(
            select(Recommendation)
            .where(
                Recommendation.league_id == UUID(league_id),
                Recommendation.user_id == user.id,
                Recommendation.status.in_(("generated", "ranked", "presented", "viewed")),
            )
            .order_by(Recommendation.priority.asc(), Recommendation.score.desc())
        )
    ).all()
    live = [r for r in rows if r.expires_at is None or r.expires_at > now]
    if refresh or not live:
        live = await generate_next_moves(
            db,
            ctx,
            league_id=league_id,
            user_id=str(user.id),
            team_id=str(team.id),
            explain=True,
        )

    return {
        "config_version_id": ctx.config_version_id,
        "team_id": str(team.id),
        "team_name": team.name,
        "count": len(live),
        "recommendations": [serialize_recommendation(r) for r in live],
    }


@router.post("/leagues/{league_id}/recommendations/refresh")
async def refresh_recommendations(
    league_id: str,
    user: User = Depends(require_league_member),
    ctx: LeagueContext = Depends(get_league_context),
    db: AsyncSession = Depends(get_db),
) -> dict:
    team = await db.scalar(
        select(Team).where(Team.league_id == UUID(league_id), Team.user_id == user.id)
    )
    if team is None:
        raise HTTPException(status_code=404, detail="No team claimed in this league")
    live = await generate_next_moves(
        db,
        ctx,
        league_id=league_id,
        user_id=str(user.id),
        team_id=str(team.id),
        explain=True,
    )
    return {
        "config_version_id": ctx.config_version_id,
        "count": len(live),
        "recommendations": [serialize_recommendation(r) for r in live],
    }


@router.get("/leagues/{league_id}/recommendations/{rec_id}")
async def get_recommendation(
    league_id: str,
    rec_id: str,
    user: User = Depends(require_league_member),
    db: AsyncSession = Depends(get_db),
) -> dict:
    rec = await _owned_rec(db, UUID(rec_id), user, league_id)
    if rec.status == "presented":
        rec.status = "viewed"
        db.add(
            RecommendationEvent(
                id=uuid4(),
                recommendation_id=rec.id,
                event_type="viewed",
                payload_json={},
            )
        )
        await db.commit()
        await db.refresh(rec)
    return serialize_recommendation(rec)


@router.post("/leagues/{league_id}/recommendations/{rec_id}/dismiss")
async def dismiss_recommendation(
    league_id: str,
    rec_id: str,
    body: RecActionBody,
    user: User = Depends(require_league_member),
    db: AsyncSession = Depends(get_db),
) -> dict:
    rec = await _owned_rec(db, UUID(rec_id), user, league_id)
    rec.status = "dismissed"
    db.add(
        RecommendationEvent(
            id=uuid4(),
            recommendation_id=rec.id,
            event_type="dismissed",
            payload_json={"note": body.note},
        )
    )
    await db.commit()
    return {"id": str(rec.id), "status": rec.status}


@router.post("/leagues/{league_id}/recommendations/{rec_id}/action")
async def action_recommendation(
    league_id: str,
    rec_id: str,
    body: RecActionBody,
    user: User = Depends(require_league_member),
    db: AsyncSession = Depends(get_db),
) -> dict:
    rec = await _owned_rec(db, UUID(rec_id), user, league_id)
    rec.status = "actioned"
    db.add(
        RecommendationEvent(
            id=uuid4(),
            recommendation_id=rec.id,
            event_type="actioned",
            payload_json={"note": body.note},
        )
    )
    await db.commit()
    return {"id": str(rec.id), "status": rec.status}


@router.get("/leagues/{league_id}/teams/{team_id}/needs")
async def team_needs(
    league_id: str,
    team_id: str,
    _: User = Depends(require_league_member),
    ctx: LeagueContext = Depends(get_league_context),
    db: AsyncSession = Depends(get_db),
) -> dict:
    from app.services.decision_orchestrator import load_league_intel

    intel = await load_league_intel(db, ctx, league_id)
    mine = next((i for i in intel if i.team_id == team_id), None)
    if mine is None:
        raise HTTPException(status_code=404, detail="Team roster not found")
    partners = [compatibility_score_safe(mine, i) for i in intel if i.team_id != team_id]
    partners.sort(key=lambda x: x["score"], reverse=True)
    return {
        "config_version_id": ctx.config_version_id,
        "analysis": mine.to_dict(),
        "trade_partners": partners[:8],
    }


def compatibility_score_safe(user, partner) -> dict:
    from app.engines.trade_discovery import compatibility_score

    return compatibility_score(user, partner)
