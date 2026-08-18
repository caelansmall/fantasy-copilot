from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_league_context
from app.core.league_context import LeagueContext
from app.db.session import get_db
from app.engines.championship_simulator import ChampionshipSimulator, TeamSeasonView
from app.services.simulate_championship import (
    build_team_views,
    cache_key,
    run_championship_for_team,
)
from app.tasks.celery_app import celery_app

router = APIRouter(tags=["simulate"])


@celery_app.task(name="app.tasks.run_championship_simulation")
def run_championship_simulation(payload: dict) -> dict:
    from app.core.league_context import LeagueContext as LC
    from app.schemas.league_config import (
        KeeperDynastyConfig,
        RosterConfig,
        ScoringConfig,
        SeasonConfig,
        WaiverConfig,
    )

    ctx = LC(
        league_id=payload["league_id"],
        config_version_id=payload["config_version_id"],
        scoring=ScoringConfig.model_validate(payload["scoring"]),
        roster=RosterConfig.model_validate(payload["roster"]),
        waivers=WaiverConfig.model_validate(payload["waivers"]),
        keeper_dynasty=KeeperDynastyConfig.model_validate(payload["keeper_dynasty"]),
        season=SeasonConfig.model_validate(payload["season"]),
    )
    teams = [TeamSeasonView(**t) for t in payload["teams"]]
    import asyncio

    result = asyncio.run(
        ChampionshipSimulator().simulate(
            ctx,
            teams=teams,
            user_team_id=payload["user_team_id"],
            n=int(payload.get("n", 5000)),
            seed=payload.get("seed", 42),
        )
    )
    out = {
        "status": "ready",
        "config_version_id": result.config_version_id,
        "summary": result.summary,
        **result.data,
    }
    try:
        import json

        import redis

        r = redis.from_url(payload.get("redis_url") or "redis://localhost:6379/0")
        r.set(payload["cache_key"], json.dumps(out), ex=900)
    except Exception:
        pass
    return out


@router.get("/leagues/{league_id}/teams/{team_id}/simulate/championship")
async def simulate_championship(
    league_id: str,
    team_id: str,
    async_mode: bool = Query(default=False),
    n: int = Query(default=3000, ge=100, le=20000),
    ctx: LeagueContext = Depends(get_league_context),
    db: AsyncSession = Depends(get_db),
) -> dict:
    if not async_mode:
        return await run_championship_for_team(
            db, ctx, league_id=league_id, team_id=team_id, n=n
        )

    model_version = f"cfg-{ctx.config_version_id[:8]}"
    key = cache_key(team_id, ctx.season.current_week, model_version)
    views = await build_team_views(db, ctx, league_id)
    from app.config import get_settings

    payload = {
        "league_id": league_id,
        "config_version_id": ctx.config_version_id,
        "scoring": ctx.scoring.model_dump(mode="json"),
        "roster": ctx.roster.model_dump(mode="json"),
        "waivers": ctx.waivers.model_dump(mode="json"),
        "keeper_dynasty": ctx.keeper_dynasty.model_dump(mode="json"),
        "season": ctx.season.model_dump(mode="json"),
        "teams": [
            {
                "team_id": v.team_id,
                "name": v.name,
                "mean_score": v.mean_score,
                "stddev": v.stddev,
                "schedule": v.schedule,
            }
            for v in views
        ],
        "user_team_id": team_id,
        "n": n,
        "seed": 42,
        "cache_key": key,
        "redis_url": get_settings().redis_url,
    }
    job = run_championship_simulation.delay(payload)
    return {
        "status": "accepted",
        "job_id": job.id,
        "config_version_id": ctx.config_version_id,
    }
