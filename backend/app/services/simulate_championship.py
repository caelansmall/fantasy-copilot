"""Shared championship simulation builder for API + chat tools."""

from __future__ import annotations

import json
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.core.league_context import LeagueContext
from app.engines.championship_simulator import ChampionshipSimulator, TeamSeasonView
from app.models.team import Team
from app.services.roster_views import load_team_roster


def cache_key(team_id: str, week: int, model_version: str) -> str:
    return f"sim:{team_id}:{week}:{model_version}"


async def _redis_get(key: str) -> dict | None:
    try:
        import redis.asyncio as redis

        client = redis.from_url(get_settings().redis_url, decode_responses=True)
        try:
            raw = await client.get(key)
            return json.loads(raw) if raw else None
        finally:
            await client.aclose()
    except Exception:
        return None


async def _redis_set(key: str, value: dict, *, ttl: int = 900) -> None:
    try:
        import redis.asyncio as redis

        client = redis.from_url(get_settings().redis_url, decode_responses=True)
        try:
            await client.set(key, json.dumps(value), ex=ttl)
        finally:
            await client.aclose()
    except Exception:
        return


async def build_team_views(
    db: AsyncSession,
    ctx: LeagueContext,
    league_id: str,
) -> list[TeamSeasonView]:
    teams_rows = (
        await db.scalars(select(Team).where(Team.league_id == UUID(league_id)))
    ).all()
    views: list[TeamSeasonView] = []
    ids = [str(t.id) for t in teams_rows]
    for i, t in enumerate(teams_rows):
        try:
            roster, _ = await load_team_roster(db, ctx, league_id, str(t.id))
            starters = [
                p
                for p in roster.players
                if p.slot.upper() not in ("BN", "BENCH", "IR", "TAXI")
            ]
            mean = sum(p.projected_points for p in starters)
            spreads = [
                (p.ceiling_points - p.floor_points) / 2
                for p in roster.players
                if p.floor_points is not None and p.ceiling_points is not None
            ]
            std = (
                sum(spreads) / max(len(spreads), 1)
                if spreads
                else max(mean * 0.15, 8.0)
            )
        except Exception:
            mean, std = 90.0, 18.0
        schedule = [
            ids[(i + w + 1) % len(ids)]
            for w in range(4)
            if ids[(i + w + 1) % len(ids)] != str(t.id)
        ]
        views.append(
            TeamSeasonView(
                team_id=str(t.id),
                name=t.name,
                mean_score=float(mean) if mean else 90.0,
                stddev=float(std),
                schedule=schedule or ([ids[(i + 1) % len(ids)]] if ids else []),
            )
        )
    return views


async def run_championship_for_team(
    db: AsyncSession,
    ctx: LeagueContext,
    *,
    league_id: str,
    team_id: str,
    n: int = 3000,
    use_cache: bool = True,
) -> dict:
    model_version = f"cfg-{ctx.config_version_id[:8]}"
    key = cache_key(team_id, ctx.season.current_week, model_version)
    if use_cache:
        cached = await _redis_get(key)
        if cached:
            return {"status": "ready", **cached}

    views = await build_team_views(db, ctx, league_id)
    result = await ChampionshipSimulator().simulate(
        ctx, teams=views, user_team_id=team_id, n=n, seed=42
    )
    your = next((v for v in views if v.team_id == team_id), None)
    out = {
        "status": "ready",
        "config_version_id": result.config_version_id,
        "summary": result.summary,
        **result.data,
        "n_simulations": n,
        "league_size": len(views),
        "playoff_teams": ctx.season.playoff_teams,
        "current_week": ctx.season.current_week,
        "regular_season_weeks": ctx.season.regular_season_weeks,
        "your_projected_score": round(your.mean_score, 1) if your else None,
        "schedule_note": (
            "Remaining opponents are a synthetic rotation until live NFL "
            "schedules are synced. Each run samples weekly scores from your "
            "projected lineup mean and variance, then ranks the league."
        ),
    }
    await _redis_set(key, out)
    return out
