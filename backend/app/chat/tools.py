"""Anthropic tool schemas + dispatch to engines (league scoped server-side)."""

from __future__ import annotations

from typing import Any
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.league_context import LeagueContext
from app.engines.base import ExternalContext
from app.engines.lineup_optimizer import LineupOptimizer
from app.engines.trade_analyzer import TradeAnalyzer
from app.engines.waiver_assistant import WaiverAssistant
from app.providers.stats_provider import DbPlayerStatsProvider, DbProjectionProvider
from app.services.roster_views import (
    load_players_as_views,
    load_team_roster,
    positional_grades,
    unrostered_candidates,
)

TOOLS = [
    {
        "name": "get_lineup_recommendation",
        "description": (
            "Get the optimal starting lineup for a team in a given week, "
            "using the league's actual scoring and roster rules."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "team_id": {"type": "string"},
                "week": {"type": "integer"},
                "mode": {
                    "type": "string",
                    "enum": ["expected_value", "floor", "ceiling"],
                },
            },
            "required": ["team_id", "week"],
        },
    },
    {
        "name": "analyze_trade",
        "description": "Evaluate a proposed trade for both sides using league-aware VOR.",
        "input_schema": {
            "type": "object",
            "properties": {
                "team_id": {"type": "string"},
                "give_player_ids": {"type": "array", "items": {"type": "string"}},
                "receive_player_ids": {"type": "array", "items": {"type": "string"}},
            },
            "required": ["team_id", "give_player_ids", "receive_player_ids"],
        },
    },
    {
        "name": "get_waiver_targets",
        "description": "Rank waiver wire targets for a team with FAAB suggestions.",
        "input_schema": {
            "type": "object",
            "properties": {"team_id": {"type": "string"}},
            "required": ["team_id"],
        },
    },
    {
        "name": "compare_starters",
        "description": (
            "Compare two players for a start/sit decision using league scoring projections."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "team_id": {"type": "string"},
                "player_a_id": {"type": "string"},
                "player_b_id": {"type": "string"},
                "week": {"type": "integer"},
            },
            "required": ["team_id", "player_a_id", "player_b_id"],
        },
    },
    {
        "name": "simulate_championship_odds",
        "description": "Return playoff/championship odds for a team.",
        "input_schema": {
            "type": "object",
            "properties": {"team_id": {"type": "string"}},
            "required": ["team_id"],
        },
    },
    {
        "name": "get_recommendations",
        "description": "Return the current Next Best Moves for this team.",
        "input_schema": {
            "type": "object",
            "properties": {"team_id": {"type": "string"}},
            "required": ["team_id"],
        },
    },
    {
        "name": "get_roster_needs",
        "description": "Return positional needs, surplus, and complementary trade partners.",
        "input_schema": {
            "type": "object",
            "properties": {"team_id": {"type": "string"}},
            "required": ["team_id"],
        },
    },
    {
        "name": "find_trade_partners",
        "description": "Find complementary trade partners and sample candidate packages.",
        "input_schema": {
            "type": "object",
            "properties": {"team_id": {"type": "string"}},
            "required": ["team_id"],
        },
    },
]


async def dispatch_tool(
    name: str,
    args: dict[str, Any],
    *,
    ctx: LeagueContext,
    db: AsyncSession,
    league_id: str,
) -> dict[str, Any]:
    """Execute a tool. League scoping comes from auth context — never from model args."""
    if name == "get_lineup_recommendation":
        team_id = args["team_id"]
        mode = args.get("mode") or "expected_value"
        roster, _ = await load_team_roster(db, ctx, league_id, team_id)
        result = await LineupOptimizer().run(
            ctx,
            roster,
            DbPlayerStatsProvider(db),
            DbProjectionProvider(db, ctx.scoring),
            ExternalContext(),
            mode=mode,
        )
        return {"summary": result.summary, **result.data}

    if name == "analyze_trade":
        team_id = args["team_id"]
        roster, _ = await load_team_roster(db, ctx, league_id, team_id)
        give = await load_players_as_views(
            db,
            ctx,
            list(args.get("give_player_ids") or []),
            week=roster.week,
            season=roster.season,
        )
        recv = await load_players_as_views(
            db,
            ctx,
            list(args.get("receive_player_ids") or []),
            week=roster.week,
            season=roster.season,
        )
        grades = await positional_grades(db, ctx, roster, league_id=league_id)
        result = await TradeAnalyzer().analyze(
            ctx,
            your_roster=roster,
            their_roster=None,
            give_players=give,
            receive_players=recv,
            your_grades=grades,
            enable_dynasty=ctx.keeper_dynasty.format == "dynasty",
        )
        return {"summary": result.summary, **result.data}

    if name == "get_waiver_targets":
        team_id = args["team_id"]
        roster, _ = await load_team_roster(db, ctx, league_id, team_id)
        candidates = await unrostered_candidates(db, ctx, league_id)
        result = await WaiverAssistant().recommend(ctx, roster, candidates)
        return {"summary": result.summary, **result.data}

    if name == "compare_starters":
        team_id = args["team_id"]
        roster, _ = await load_team_roster(db, ctx, league_id, team_id)
        week = int(args.get("week") or roster.week)
        views = await load_players_as_views(
            db,
            ctx,
            [args["player_a_id"], args["player_b_id"]],
            week=week,
            season=roster.season,
        )
        by_id = {v.player_id: v for v in views}
        # Prefer roster copies
        for p in roster.players:
            by_id[p.player_id] = p
        a = by_id.get(args["player_a_id"])
        b = by_id.get(args["player_b_id"])
        if not a or not b:
            return {"error": "One or both players not found"}
        better = a if a.projected_points >= b.projected_points else b
        worse = b if better is a else a
        return {
            "player_a": {
                "id": a.player_id,
                "name": a.full_name,
                "position": a.position,
                "projected_points": a.projected_points,
            },
            "player_b": {
                "id": b.player_id,
                "name": b.full_name,
                "position": b.position,
                "projected_points": b.projected_points,
            },
            "recommendation": better.full_name,
            "edge": round(better.projected_points - worse.projected_points, 2),
            "scoring_note": (
                f"Projections scored with this league's config "
                f"(rec multiplier={ctx.scoring.multipliers.get('rec', 0)})"
            ),
        }

    if name == "simulate_championship_odds":
        from app.services.simulate_championship import run_championship_for_team

        team_id = args["team_id"]
        out = await run_championship_for_team(
            db, ctx, league_id=league_id, team_id=team_id, n=2000
        )
        return {
            "summary": out.get("summary"),
            "playoff_probability": out.get("playoff_probability"),
            "championship_probability": out.get("championship_probability"),
            "seed_distribution": out.get("seed_distribution"),
            "config_version_id": out.get("config_version_id"),
        }

    if name == "get_recommendations":
        from app.models.recommendation import Recommendation
        from app.services.decision_orchestrator import (
            generate_next_moves,
            serialize_recommendation,
        )
        from sqlalchemy import select

        team_id = args["team_id"]
        from app.models.team import Team

        team = await db.get(Team, UUID(team_id))
        if team is None or team.user_id is None:
            return {"error": "Team not found"}
        rows = (
            await db.scalars(
                select(Recommendation).where(
                    Recommendation.league_id == team.league_id,
                    Recommendation.user_id == team.user_id,
                    Recommendation.status.in_(("generated", "ranked", "presented", "viewed")),
                )
            )
        ).all()
        if not rows:
            rows = await generate_next_moves(
                db,
                ctx,
                league_id=league_id,
                user_id=str(team.user_id),
                team_id=team_id,
                explain=False,
            )
        return {
            "recommendations": [serialize_recommendation(r) for r in rows[:8]],
        }

    if name in ("get_roster_needs", "find_trade_partners"):
        from app.engines.trade_discovery import compatibility_score, generate_candidates
        from app.services.decision_orchestrator import load_league_intel

        team_id = args["team_id"]
        intel = await load_league_intel(db, ctx, league_id)
        mine = next((i for i in intel if i.team_id == team_id), None)
        if mine is None:
            return {"error": "Team not found"}
        partners = [
            compatibility_score(mine, i) for i in intel if i.team_id != team_id
        ]
        partners.sort(key=lambda x: x["score"], reverse=True)
        sample = []
        if name == "find_trade_partners":
            by_id = {i.team_id: i for i in intel}
            for row in partners[:3]:
                other = by_id.get(row["team_id"])
                if not other:
                    continue
                for cand in generate_candidates(mine, other, compatibility=row["score"])[:2]:
                    sample.append(
                        {
                            "partner": other.team_name,
                            "give": [p.full_name for p in cand.give],
                            "receive": [p.full_name for p in cand.receive],
                            "kind": cand.kind,
                        }
                    )
        return {
            "needs": mine.to_dict(),
            "partners": partners[:6],
            "candidates": sample,
        }

    return {"error": f"Unknown tool: {name}"}
