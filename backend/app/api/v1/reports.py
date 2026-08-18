from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_league_context
from app.core.league_context import LeagueContext
from app.db.session import get_db
from app.engines.base import ExternalContext
from app.engines.team_analyzer import TeamAnalyzer
from app.engines.waiver_assistant import WaiverAssistant
from app.providers.stats_provider import DbPlayerStatsProvider, DbProjectionProvider
from app.services.roster_views import load_team_roster, unrostered_candidates

router = APIRouter(tags=["reports"])


@router.get("/leagues/{league_id}/teams/{team_id}/reports/weekly")
async def weekly_report(
    league_id: str,
    team_id: str,
    ctx: LeagueContext = Depends(get_league_context),
    db: AsyncSession = Depends(get_db),
) -> dict:
    roster, _ = await load_team_roster(db, ctx, league_id, team_id)
    analysis = await TeamAnalyzer().run(
        ctx,
        roster,
        DbPlayerStatsProvider(db),
        DbProjectionProvider(db, ctx.scoring),
        ExternalContext(),
    )
    candidates = await unrostered_candidates(db, ctx, league_id)
    waivers = await WaiverAssistant().recommend(ctx, roster, candidates)

    grades = analysis.data.get("grades", {})
    grade_lines = ", ".join(f"{pos} {g.get('grade')}" for pos, g in grades.items())
    top_waivers = waivers.data.get("recommendations", [])[:3]
    waiver_lines = (
        "; ".join(
            f"{w['name']} (${w['faab_bid']})" for w in top_waivers
        )
        or "none"
    )

    digest = (
        f"Week {roster.week} digest — {ctx.keeper_dynasty.format}, "
        f"rec={ctx.scoring.multipliers.get('rec', 0)}.\n"
        f"Team grades: {grade_lines or 'n/a'}.\n"
        f"{analysis.summary}\n"
        f"Waiver watch: {waiver_lines}."
    )
    return {
        "config_version_id": ctx.config_version_id,
        "week": roster.week,
        "season": roster.season,
        "digest": digest,
        "analysis": {
            "summary": analysis.summary,
            "grades": grades,
            "bye_collisions": analysis.data.get("bye_collisions", []),
            "injury_flags": analysis.data.get("injury_flags", []),
        },
        "waivers": {
            "summary": waivers.summary,
            "top": top_waivers,
        },
    }
