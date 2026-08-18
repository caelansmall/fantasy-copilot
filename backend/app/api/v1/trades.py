from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_league_context
from app.config import get_settings
from app.core.league_context import LeagueContext
from app.db.session import get_db
from app.engines.trade_analyzer import TradeAnalyzer
from app.services.roster_views import load_players_as_views, load_team_roster, positional_grades

router = APIRouter(tags=["trades"])


class TradeAnalyzeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    team_id: str
    counterparty_team_id: str | None = None
    give_player_ids: list[str] = Field(default_factory=list)
    receive_player_ids: list[str] = Field(default_factory=list)
    give_pick_rounds: list[int] = Field(default_factory=list)
    receive_pick_rounds: list[int] = Field(default_factory=list)


@router.post("/leagues/{league_id}/trades/analyze")
async def analyze_trade(
    league_id: str,
    body: TradeAnalyzeRequest,
    enable_dynasty: bool = Query(
        default=False,
        description="Feature flag: blend age curves / draft capital for dynasty leagues",
    ),
    ctx: LeagueContext = Depends(get_league_context),
    db: AsyncSession = Depends(get_db),
) -> dict:
    if not body.give_player_ids and not body.receive_player_ids:
        raise HTTPException(status_code=422, detail="Provide give and/or receive players")

    your_roster, _ = await load_team_roster(db, ctx, league_id, body.team_id)
    their_roster = None
    their_grades = None
    if body.counterparty_team_id:
        their_roster, _ = await load_team_roster(
            db, ctx, league_id, body.counterparty_team_id
        )
        their_grades = await positional_grades(
            db, ctx, their_roster, league_id=league_id
        )

    give = await load_players_as_views(
        db,
        ctx,
        body.give_player_ids,
        week=your_roster.week,
        season=your_roster.season,
    )
    recv = await load_players_as_views(
        db,
        ctx,
        body.receive_player_ids,
        week=your_roster.week,
        season=your_roster.season,
    )
    # Prefer roster copies when players are on the team (keeps slot context)
    yours = {p.player_id: p for p in your_roster.players}
    give = [yours.get(p.player_id, p) for p in give]
    if their_roster:
        theirs = {p.player_id: p for p in their_roster.players}
        recv = [theirs.get(p.player_id, p) for p in recv]

    grades = await positional_grades(db, ctx, your_roster, league_id=league_id)
    settings = get_settings()
    dynasty_flag = enable_dynasty or settings.enable_dynasty_trade_mode

    result = await TradeAnalyzer().analyze(
        ctx,
        your_roster=your_roster,
        their_roster=their_roster,
        give_players=give,
        receive_players=recv,
        your_grades=grades,
        their_grades=their_grades,
        give_picks=body.give_pick_rounds,
        receive_picks=body.receive_pick_rounds,
        enable_dynasty=dynasty_flag and ctx.keeper_dynasty.format == "dynasty",
    )
    return {
        "config_version_id": result.config_version_id,
        "summary": result.summary,
        **result.data,
    }


@router.get("/leagues/{league_id}/trade-board")
async def trade_board(
    league_id: str,
    ctx: LeagueContext = Depends(get_league_context),
    db: AsyncSession = Depends(get_db),
) -> dict:
    from app.services.decision_orchestrator import load_league_intel

    intel = await load_league_intel(db, ctx, league_id)
    players = []
    for team in intel:
        for p in team.players:
            if p.position in ("K", "DEF"):
                continue
            players.append(
                {
                    "player_id": p.player_id,
                    "name": p.full_name,
                    "position": p.position,
                    "team_id": team.team_id,
                    "team_name": team.team_name,
                    "projected_points": p.projected_points,
                }
            )
    players.sort(key=lambda r: (-float(r["projected_points"]), r["name"]))
    return {
        "config_version_id": ctx.config_version_id,
        "teams": [
            {"team_id": t.team_id, "team_name": t.team_name} for t in intel
        ],
        "players": players,
    }


@router.post("/leagues/{league_id}/trades/generate")
async def generate_trades(
    league_id: str,
    team_id: str = Query(...),
    limit: int = Query(4, ge=2, le=4),
    offset: int = Query(0, ge=0),
    anchor_player_id: str | None = Query(default=None),
    anchor_team_id: str | None = Query(default=None),
    ctx: LeagueContext = Depends(get_league_context),
    db: AsyncSession = Depends(get_db),
) -> dict:
    from app.engines.trade_discovery import compatibility_score, generate_even_candidates
    from app.services.decision_orchestrator import load_league_intel
    from app.services.market_values import load_market_index, values_for_players

    intel = await load_league_intel(db, ctx, league_id)
    user = next((i for i in intel if i.team_id == team_id), None)
    if user is None:
        raise HTTPException(status_code=404, detail="Team not found")
    partners = [compatibility_score(user, other) for other in intel if other.team_id != team_id]
    partners.sort(key=lambda x: x["score"], reverse=True)

    market = await load_market_index(ctx)
    all_players = [p for team in intel for p in team.players]
    market_values = values_for_players(all_players, market, ctx)
    source_names = []
    if any("sleeper_rank" in (v.get("sources") or {}) for v in market_values.values()):
        source_names.append("Sleeper")
    if any("ffc_adp" in (v.get("sources") or {}) for v in market_values.values()):
        source_names.append("Fantasy Football Calculator")
    if any("espn_rank" in (v.get("sources") or {}) for v in market_values.values()):
        source_names.append("ESPN")
    source_names.append("League projections")

    even = generate_even_candidates(
        user,
        intel,
        max_per_partner=16,
        anchor_player_id=anchor_player_id,
        anchor_team_id=anchor_team_id,
        market_values=market_values,
        ctx=ctx,
    )
    if even:
        start = offset % len(even)
        rotated = even[start:] + even[:start]
        batch = rotated[:limit]
    else:
        batch = []

    candidates = []
    for cand, scored in batch:
        candidates.append(
            {
                "kind": cand.kind,
                "partner_team_id": cand.partner_team_id,
                "partner_name": cand.partner_name,
                "compatibility": cand.compatibility,
                "even_score": scored["even_score"],
                "value_even": scored["value_even"],
                "your_trade_grade": scored["your_trade_grade"],
                "their_trade_grade": scored["their_trade_grade"],
                "your_weekly_delta": scored["your_weekly_delta"],
                "their_weekly_delta": scored["their_weekly_delta"],
                "tilt": scored["tilt"],
                "why": scored["why"],
                "give": [
                    {
                        "player_id": p.player_id,
                        "name": p.full_name,
                        "position": p.position,
                        "projected_points": p.projected_points,
                        "market": market_values.get(p.player_id),
                    }
                    for p in cand.give
                ],
                "receive": [
                    {
                        "player_id": p.player_id,
                        "name": p.full_name,
                        "position": p.position,
                        "projected_points": p.projected_points,
                        "market": market_values.get(p.player_id),
                    }
                    for p in cand.receive
                ],
            }
        )
    return {
        "config_version_id": ctx.config_version_id,
        "needs": user.to_dict(),
        "partners": partners[:8],
        "candidates": candidates,
        "total_even": len(even),
        "offset": offset,
        "limit": limit,
        "sources": source_names,
        "anchor_player_id": anchor_player_id,
        "anchor_team_id": anchor_team_id,
    }


@router.post("/leagues/{league_id}/trades/simulate")
async def simulate_trade(
    league_id: str,
    body: TradeAnalyzeRequest,
    ctx: LeagueContext = Depends(get_league_context),
    db: AsyncSession = Depends(get_db),
) -> dict:
    from app.engines.lineup_optimizer import LineupOptimizer
    from app.engines.trade_discovery import apply_trade
    from app.providers.stats_provider import NullProjectionProvider, NullStatsProvider
    from app.engines.base import ExternalContext

    analyzed = await analyze_trade(league_id, body, False, ctx, db)
    your_roster, _ = await load_team_roster(db, ctx, league_id, body.team_id)
    give = await load_players_as_views(
        db, ctx, body.give_player_ids, week=your_roster.week, season=your_roster.season
    )
    recv = await load_players_as_views(
        db, ctx, body.receive_player_ids, week=your_roster.week, season=your_roster.season
    )
    after = apply_trade(your_roster, set(body.give_player_ids), recv)
    opt = LineupOptimizer()
    before = await opt.run(
        ctx, your_roster, NullStatsProvider(), NullProjectionProvider(), ExternalContext()
    )
    after_opt = await opt.run(
        ctx, after, NullStatsProvider(), NullProjectionProvider(), ExternalContext()
    )
    weekly_delta = float(after_opt.data["expected_points"]) - float(before.data["expected_points"])
    playoff = max(-0.15, min(0.15, weekly_delta * 0.012))
    champ = max(-0.08, min(0.08, weekly_delta * 0.006))
    return {
        "config_version_id": ctx.config_version_id,
        "analysis": analyzed,
        "before": {"weekly_projection": before.data["expected_points"]},
        "after": {"weekly_projection": after_opt.data["expected_points"]},
        "weekly_point_delta": round(weekly_delta, 2),
        "playoff_probability_delta": round(playoff, 4),
        "championship_probability_delta": round(champ, 4),
        "simulation_mode": "weekly_proxy",
        "give": [p.full_name for p in give],
        "receive": [p.full_name for p in recv],
    }
