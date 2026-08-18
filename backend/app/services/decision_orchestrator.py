"""Proactive decision orchestrator: analyze → generate → simulate → rank → store."""

from __future__ import annotations

import logging
from collections import defaultdict
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.league_context import LeagueContext
from app.engines.base import ExternalContext, Roster
from app.engines.lineup_optimizer import LineupOptimizer
from app.engines.recommendation_ranker import (
    RANK_FORMULA_VERSION,
    acceptance_probability,
    fairness_score,
    lineup_recommendation_score,
    recommendation_label,
    team_benefit_score,
    trade_recommendation_score,
    waiver_recommendation_score,
)
from app.engines.roster_intelligence import RosterIntel, analyze_roster
from app.engines.trade_analyzer import TradeAnalyzer
from app.engines.trade_discovery import (
    TradeCandidate,
    apply_trade,
    compatibility_score,
    generate_candidates,
)
from app.engines.waiver_assistant import WaiverAssistant
from app.models.recommendation import Recommendation, RecommendationEvent
from app.models.team import Team
from app.providers.stats_provider import NullProjectionProvider, NullStatsProvider
from app.scoring.replacement_level import PlayerProjectionPoints
from app.services.ai_explain import explain_recommendation
from app.services.roster_views import load_team_roster, unrostered_candidates

logger = logging.getLogger(__name__)

ACTIVE_STATUSES = {"generated", "ranked", "presented", "viewed"}


def _player_brief(p) -> dict:
    return {
        "player_id": p.player_id,
        "name": p.full_name,
        "position": p.position,
        "projected_points": round(float(p.projected_points), 2),
    }


def _trade_side_grade(weekly_delta: float, *, need_filled: bool) -> str:
    score = weekly_delta + (1.8 if need_filled else 0.0)
    if score >= 3.0:
        return "A"
    if score >= 1.2:
        return "B"
    if score >= 0.0:
        return "C"
    if score >= -1.5:
        return "D"
    return "F"


def _weekly_to_odds(weekly_delta: float) -> tuple[float, float]:
    """Conservative mapping used when a full Monte Carlo pass is skipped."""
    playoff = max(-0.15, min(0.15, weekly_delta * 0.012))
    champ = max(-0.08, min(0.08, weekly_delta * 0.006))
    return playoff, champ


async def _lineup_points(ctx: LeagueContext, roster: Roster) -> float:
    result = await LineupOptimizer().run(
        ctx,
        roster,
        NullStatsProvider(),
        NullProjectionProvider(),
        ExternalContext(),
    )
    return float(result.data.get("expected_points") or 0.0)


async def _lineup_swap(ctx: LeagueContext, roster: Roster) -> dict | None:
    result = await LineupOptimizer().run(
        ctx,
        roster,
        NullStatsProvider(),
        NullProjectionProvider(),
        ExternalContext(),
    )
    current_starters = {
        p.player_id
        for p in roster.players
        if p.slot.upper() not in ("BN", "BENCH", "IR", "TAXI", "RESERVE")
    }
    optimized_ids: list[tuple[str, str, str, float]] = []
    for slot, players in (result.data.get("lineup") or {}).items():
        for p in players:
            optimized_ids.append(
                (p["player_id"], p["name"], slot, float(p["projected_points"]))
            )
    opt_set = {pid for pid, *_ in optimized_ids}
    sit = [p for p in roster.players if p.player_id in current_starters and p.player_id not in opt_set]
    start = [
        p
        for p in roster.players
        if p.player_id in opt_set and p.player_id not in current_starters
    ]
    if not sit or not start:
        return None
    current_pts = sum(
        p.projected_points
        for p in roster.players
        if p.player_id in current_starters
    )
    opt_pts = float(result.data.get("expected_points") or 0.0)
    delta = opt_pts - current_pts
    if delta < 0.8:
        return None
    return {
        "start": start[0],
        "bench": sit[0],
        "weekly_delta": round(delta, 2),
        "expected_points": opt_pts,
    }


async def load_league_intel(
    db: AsyncSession,
    ctx: LeagueContext,
    league_id: str,
) -> list[RosterIntel]:
    teams = (
        await db.scalars(select(Team).where(Team.league_id == UUID(league_id)))
    ).all()
    rosters: list[tuple[Team, Roster]] = []
    pool: list[PlayerProjectionPoints] = []
    for team in teams:
        try:
            roster, _ = await load_team_roster(db, ctx, league_id, str(team.id))
        except Exception:
            continue
        rosters.append((team, roster))
        pool.extend(
            PlayerProjectionPoints(p.player_id, p.position, p.projected_points)
            for p in roster.players
        )
    from app.scoring.positional_value import position_asset_scores

    samples: dict[str, list[float]] = defaultdict(list)
    for _team, roster in rosters:
        for pos, score in position_asset_scores(ctx, roster.players).items():
            samples[pos].append(score)
    intel: list[RosterIntel] = []
    for team, roster in rosters:
        intel.append(
            await analyze_roster(
                ctx,
                roster,
                team_name=team.name,
                league_pool=pool,
                league_vor_samples=dict(samples),
            )
        )
    return intel


async def generate_next_moves(
    db: AsyncSession,
    ctx: LeagueContext,
    *,
    league_id: str,
    user_id: str,
    team_id: str,
    explain: bool = True,
) -> list[Recommendation]:
    intel = await load_league_intel(db, ctx, league_id)
    user = next((i for i in intel if i.team_id == team_id), None)
    if user is None:
        return []

    user_roster, _ = await load_team_roster(db, ctx, league_id, team_id)
    partners = [i for i in intel if i.team_id != team_id]
    compat = [compatibility_score(user, p) for p in partners]
    compat.sort(key=lambda x: x["score"], reverse=True)
    top_partners = [c for c in compat if c["score"] >= 0.35][:5] or compat[:3]
    partner_by_id = {p.team_id: p for p in partners}

    drafts: list[dict] = []

    # --- Trades ---
    analyzer = TradeAnalyzer()
    for row in top_partners:
        partner = partner_by_id.get(row["team_id"])
        if partner is None:
            continue
        their_roster, _ = await load_team_roster(db, ctx, league_id, partner.team_id)
        cands = generate_candidates(user, partner, compatibility=row["score"])
        for cand in cands[:8]:
            scored = await _score_trade(
                ctx,
                analyzer,
                user=user,
                partner=partner,
                user_roster=user_roster,
                their_roster=their_roster,
                cand=cand,
            )
            if scored:
                drafts.append(scored)

    # --- Waivers ---
    candidates = await unrostered_candidates(db, ctx, league_id)
    waiver = await WaiverAssistant().recommend(ctx, user_roster, candidates)
    for rec in (waiver.data.get("recommendations") or [])[:5]:
        weekly = float(rec.get("weekly_vor") or rec.get("projected_points") or 0)
        if weekly <= 0.4:
            continue
        drop = _worst_bench(user_roster)
        faab = int(rec.get("faab_bid") or 0)
        budget = float(waiver.data.get("remaining_faab") or 100)
        score = waiver_recommendation_score(
            weekly_delta=weekly,
            fit=float(rec.get("roster_fit_multiplier") or 1.0) / 1.6,
            faab_frac=faab / max(budget, 1),
        )
        payload = {
            "type": "waiver",
            "waiver": {
                "claim": rec.get("name"),
                "claim_player_id": rec.get("player_id"),
                "drop": drop["name"] if drop else None,
                "drop_player_id": drop["player_id"] if drop else None,
                "faab_bid": faab,
                "position": rec.get("position"),
                "projected_points": rec.get("projected_points"),
                "weekly_vor": rec.get("weekly_vor"),
            },
            "impact": {"weekly_points": round(weekly, 2)},
            "roster": {
                "need": user.primary_need,
                "surplus": user.primary_surplus,
                "grades": user.grades,
            },
            "why": (
                f"{rec.get('name')} projects {float(rec.get('projected_points') or 0):.1f} "
                f"pts/wk at {rec.get('position')}"
                + (
                    f", a position you grade {user.grades.get(rec.get('position') or '', 'C')}"
                    if rec.get("position")
                    else ""
                )
                + (
                    f". Primary roster need is {user.primary_need}."
                    if user.primary_need
                    else "."
                )
            ),
            "evidence": rec,
        }
        drafts.append(
            {
                "type": "waiver",
                "score": score,
                "confidence": 0.62,
                "title": f"Claim {rec.get('name')}",
                "summary": (
                    f"+{weekly:.1f} weekly VOR"
                    + (f" · drop {drop['name']}" if drop else "")
                    + f" · FAAB ${faab}"
                ),
                "payload": payload,
                "expires_in_hours": 48,
            }
        )

    # --- Lineup ---
    swap = await _lineup_swap(ctx, user_roster)
    if swap:
        start, bench = swap["start"], swap["bench"]
        score = lineup_recommendation_score(weekly_delta=swap["weekly_delta"])
        payload = {
            "type": "lineup",
            "lineup": {
                "start": start.full_name,
                "start_player_id": start.player_id,
                "start_position": start.position,
                "start_points": round(start.projected_points, 2),
                "bench": bench.full_name,
                "bench_player_id": bench.player_id,
                "bench_position": bench.position,
                "bench_points": round(bench.projected_points, 2),
            },
            "impact": {"weekly_points": swap["weekly_delta"]},
            "roster": {
                "need": user.primary_need,
                "surplus": user.primary_surplus,
                "grades": user.grades,
            },
            "why": (
                f"{start.full_name} projects {start.projected_points:.1f} vs "
                f"{bench.full_name} at {bench.projected_points:.1f} in this league's scoring."
            ),
        }
        drafts.append(
            {
                "type": "lineup",
                "score": score,
                "confidence": 0.78,
                "title": f"Start {start.full_name}",
                "summary": f"+{swap['weekly_delta']:.1f} expected points vs {bench.full_name}",
                "payload": payload,
                "expires_in_hours": 72,
            }
        )

    # Strategy blurb
    if user.primary_need:
        drafts.append(
            {
                "type": "strategy",
                "score": 35.0,
                "confidence": 0.7,
                "title": f"Primary need: {user.primary_need}",
                "summary": (
                    f"Biggest weakness is {user.primary_need}"
                    + (f"; surplus at {user.primary_surplus}." if user.primary_surplus else ".")
                ),
                "payload": {
                    "type": "strategy",
                    "roster": user.to_dict(),
                    "partners": top_partners,
                    "why": (
                        f"Positional grades vs the league: "
                        + ", ".join(f"{pos} {grade}" for pos, grade in user.grades.items())
                        + "."
                    ),
                },
                "expires_in_hours": 168,
            }
        )

    drafts.sort(key=lambda d: d["score"], reverse=True)
    drafts = drafts[:12]
    for i, d in enumerate(drafts):
        d["priority"] = i + 1
        d["payload"]["rank"] = {
            "score": d["score"],
            "label": recommendation_label(d["score"]),
            "formula_version": RANK_FORMULA_VERSION,
        }

    # Expire previous active recs for this user/league
    existing = (
        await db.scalars(
            select(Recommendation).where(
                Recommendation.league_id == UUID(league_id),
                Recommendation.user_id == UUID(user_id),
                Recommendation.status.in_(ACTIVE_STATUSES),
            )
        )
    ).all()
    now = datetime.now(tz=UTC)
    for row in existing:
        row.status = "superseded"
        row.expires_at = now

    stored: list[Recommendation] = []
    for d in drafts:
        explanation = None
        if explain:
            explanation = await explain_recommendation(d["payload"])
        rec = Recommendation(
            id=uuid4(),
            user_id=UUID(user_id),
            league_id=UUID(league_id),
            team_id=UUID(team_id),
            type=d["type"],
            priority=d["priority"],
            score=d["score"],
            confidence=d["confidence"],
            title=d["title"],
            summary=d["summary"],
            explanation=explanation,
            structured_payload=d["payload"],
            status="presented",
            rank_formula_version=RANK_FORMULA_VERSION,
            expires_at=now + timedelta(hours=int(d["expires_in_hours"])),
        )
        db.add(rec)
        db.add(
            RecommendationEvent(
                id=uuid4(),
                recommendation_id=rec.id,
                event_type="presented",
                payload_json={"score": d["score"]},
            )
        )
        stored.append(rec)
    await db.commit()
    for rec in stored:
        await db.refresh(rec)
    return stored


async def _score_trade(
    ctx: LeagueContext,
    analyzer: TradeAnalyzer,
    *,
    user: RosterIntel,
    partner: RosterIntel,
    user_roster: Roster,
    their_roster: Roster,
    cand: TradeCandidate,
) -> dict | None:
    analysis = await analyzer.analyze(
        ctx,
        your_roster=user_roster,
        their_roster=their_roster,
        give_players=cand.give,
        receive_players=cand.receive,
        your_grades=user.grades,
        their_grades=partner.grades,
    )
    after_you = apply_trade(
        user_roster,
        {p.player_id for p in cand.give},
        cand.receive,
    )
    after_them = apply_trade(
        their_roster,
        {p.player_id for p in cand.receive},
        cand.give,
    )
    before_you = user.weekly_projection
    after_you_pts = await _lineup_points(ctx, after_you)
    before_them = partner.weekly_projection
    after_them_pts = await _lineup_points(ctx, after_them)
    weekly = after_you_pts - before_you
    partner_weekly = after_them_pts - before_them
    if weekly < -0.4 and analysis.data.get("verdict") == "decline":
        return None

    playoff, champ = _weekly_to_odds(weekly)
    fairness = fairness_score(
        float(analysis.data.get("your_give_value") or 0),
        float(analysis.data.get("your_receive_value") or 0),
    )
    need_filled = any(p.position == user.primary_need for p in cand.receive)
    surplus_spent = any(p.position == user.primary_surplus for p in cand.give)
    partner_need = any(p.position == partner.primary_need for p in cand.give)
    benefit = team_benefit_score(
        weekly_delta=weekly, need_filled=need_filled, surplus_spent=surplus_spent
    )
    accept = acceptance_probability(
        fairness=fairness,
        partner_weekly_delta=partner_weekly,
        partner_need_filled=partner_need,
    )
    fit = 0.55 + (0.25 if need_filled else 0) + (0.15 if surplus_spent else 0)
    score = trade_recommendation_score(
        championship_delta=champ,
        playoff_delta=playoff,
        weekly_delta=weekly,
        roster_fit=fit,
        acceptance=accept,
    )
    if score < 28:
        return None

    give_names = [p.full_name for p in cand.give]
    recv_names = [p.full_name for p in cand.receive]
    your_trade_grade = _trade_side_grade(weekly, need_filled=need_filled)
    their_trade_grade = _trade_side_grade(partner_weekly, need_filled=partner_need)
    payload = {
        "type": "trade",
        "trade": {
            "give": give_names,
            "receive": recv_names,
            "give_players": [_player_brief(p) for p in cand.give],
            "receive_players": [_player_brief(p) for p in cand.receive],
            "give_player_ids": [p.player_id for p in cand.give],
            "receive_player_ids": [p.player_id for p in cand.receive],
            "kind": cand.kind,
            "partner_team_id": cand.partner_team_id,
            "partner_name": cand.partner_name,
        },
        "impact": {
            "weekly_points": round(weekly, 2),
            "playoff_probability": round(playoff, 4),
            "championship_probability": round(champ, 4),
            "simulation_mode": "weekly_proxy",
        },
        "fairness_score": fairness,
        "team_benefit_score": benefit,
        "acceptance_probability": accept,
        "your_trade_grade": your_trade_grade,
        "their_trade_grade": their_trade_grade,
        "roster": {
            "need": user.primary_need,
            "surplus": user.primary_surplus,
            "grades": user.grades,
            "team_name": user.team_name,
        },
        "you": {
            "team_name": user.team_name,
            "grades": user.grades,
            "need": user.primary_need,
            "surplus": user.primary_surplus,
            "trade_grade": your_trade_grade,
            "weekly_before": round(before_you, 2),
            "weekly_after": round(after_you_pts, 2),
            "weekly_delta": round(weekly, 2),
        },
        "partner": {
            "team_name": partner.team_name,
            "need": partner.primary_need,
            "surplus": partner.primary_surplus,
            "grades": partner.grades,
            "trade_grade": their_trade_grade,
            "weekly_delta": round(partner_weekly, 2),
            "weekly_before": round(before_them, 2),
            "weekly_after": round(after_them_pts, 2),
        },
        "why": (
            f"You grade {user.grades.get(user.primary_need, 'C')} at "
            f"{user.primary_need or 'your weakest spot'}"
            + (
                f" and have surplus at {user.primary_surplus}"
                if user.primary_surplus
                else ""
            )
            + f". {partner.team_name} grades "
            + f"{partner.grades.get(partner.primary_need, 'C')} at "
            + f"{partner.primary_need or 'their weakest spot'}"
            + (
                f" and can deal {partner.primary_surplus}"
                if partner.primary_surplus
                else ""
            )
            + f". Trade grade for you: {your_trade_grade}; "
            + f"for them: {their_trade_grade}."
        ),
        "compatibility": cand.compatibility,
        "engine": analysis.data,
    }
    return {
        "type": "trade",
        "score": score,
        "confidence": 0.58 if abs(weekly) < 1.5 else 0.7,
        "title": f"Trade for {recv_names[0]}",
        "summary": (
            f"Give {' + '.join(give_names)} · get {' + '.join(recv_names)} · "
            f"{weekly:+.1f} pts/wk · {accept:.0%} accept"
        ),
        "payload": payload,
        "expires_in_hours": 168,
    }


def _worst_bench(roster: Roster) -> dict | None:
    bench = [
        p
        for p in roster.players
        if p.slot.upper() in ("BN", "BENCH") and p.position not in ("K", "DEF")
    ]
    if not bench:
        return None
    worst = min(bench, key=lambda p: p.projected_points)
    return {"player_id": worst.player_id, "name": worst.full_name}


def serialize_recommendation(rec: Recommendation) -> dict:
    return {
        "id": str(rec.id),
        "type": rec.type,
        "priority": rec.priority,
        "score": rec.score,
        "confidence": rec.confidence,
        "title": rec.title,
        "summary": rec.summary,
        "explanation": rec.explanation,
        "structured_payload": rec.structured_payload,
        "status": rec.status,
        "rank_formula_version": rec.rank_formula_version,
        "created_at": rec.created_at.isoformat() if rec.created_at else None,
        "expires_at": rec.expires_at.isoformat() if rec.expires_at else None,
        "href": _href(rec),
    }


def _href(rec: Recommendation) -> str:
    league = str(rec.league_id)
    if rec.type == "trade":
        return f"/leagues/{league}/trades"
    if rec.type == "waiver":
        return f"/leagues/{league}/waivers"
    if rec.type == "lineup":
        return f"/leagues/{league}/lineup"
    return f"/leagues/{league}/roster"
