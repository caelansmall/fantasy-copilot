"""Waiver assistant with ROS VOR ranking and static FAAB curve."""

from __future__ import annotations

from app.core.league_context import LeagueContext
from app.engines.base import ExternalContext, RecommendationResult, Roster, RosterPlayerView
from app.services.player_eligibility import player_is_claimable
from app.scoring.replacement_level import (
    PlayerProjectionPoints,
    compute_replacement_levels,
    compute_vor,
)

# TODO(calibrate-from-history): replace with league bid history once transactions populated
# scarcity_percentile (0-1, higher = scarcer) → fraction of remaining FAAB
_FAAB_CURVE = [
    (0.99, 0.42),
    (0.95, 0.28),
    (0.90, 0.18),
    (0.80, 0.10),
    (0.60, 0.05),
    (0.00, 0.01),
]


def faab_budget_fraction(scarcity_percentile: float) -> float:
    """Static Phase-1 curve; top-1% of pool ≈ 35-45% of remaining budget."""
    p = max(0.0, min(1.0, scarcity_percentile))
    for threshold, frac in _FAAB_CURVE:
        if p >= threshold:
            return frac
    return 0.01


def guillotine_urgency_multiplier(ctx: LeagueContext) -> float:
    """Higher urgency when a cut is imminent."""
    kd = ctx.keeper_dynasty
    if kd.format != "guillotine" and not kd.elimination_enabled:
        return 1.0
    weeks = kd.weeks_until_next_cut
    if weeks is None:
        weeks = 1
    weeks = max(1, int(weeks))
    # Next-week cut → 1.55x; farther cuts taper toward 1.15x
    return 1.15 + (0.40 / weeks)


def _effective_points(candidate: RosterPlayerView, *, prefer_floor: bool) -> float:
    if prefer_floor:
        if candidate.floor_points is not None:
            return float(candidate.floor_points)
        return float(candidate.projected_points) * 0.85
    return float(candidate.projected_points)


def _roster_fit_multiplier(
    candidate: RosterPlayerView,
    roster: Roster,
    week: int,
    *,
    guillotine: bool,
) -> float:
    mult = 1.0
    by_pos_bye: dict[str, list[int]] = {}
    injured_holes = 0
    for p in roster.players:
        if p.slot.upper() in ("BN", "BENCH", "IR", "TAXI"):
            continue
        if p.bye_week is not None:
            by_pos_bye.setdefault(p.position, []).append(p.bye_week)
        if p.status and p.status.lower() not in ("active",):
            if p.position == candidate.position:
                injured_holes += 1
    byes = by_pos_bye.get(candidate.position, [])
    if byes.count(week) >= 1:
        mult += 0.15
    if len(set(byes)) == 1 and len(byes) >= 2:
        mult += 0.1
    if injured_holes:
        # Guillotine: injury holes are existential, not just opportunity cost
        mult += (0.35 if guillotine else 0.2) * injured_holes
    return mult


def _drop_candidate(roster: Roster, add_position: str) -> dict | None:
    bench = [
        p
        for p in roster.players
        if p.slot.upper() in ("BN", "BENCH") and p.position not in ("K", "DEF")
    ]
    if not bench:
        return None
    same = [p for p in bench if p.position == add_position]
    pool = same or bench
    worst = min(pool, key=lambda p: p.projected_points)
    return {
        "player_id": worst.player_id,
        "name": worst.full_name,
        "position": worst.position,
        "projected_points": round(worst.projected_points, 2),
    }


def _waiver_reason(
    ctx: LeagueContext,
    roster: Roster,
    candidate: dict,
) -> tuple[str, str]:
    pos = str(candidate.get("position") or "")
    injured = [
        p
        for p in roster.players
        if p.position == pos
        and p.slot.upper() not in ("BN", "BENCH", "IR", "TAXI", "RESERVE")
        and p.status
        and p.status.lower() not in ("active", "healthy")
    ]
    if injured:
        return "injury_fill", "Starting for injured player"
    bye_holes = [
        p
        for p in roster.players
        if p.position == pos
        and p.slot.upper() not in ("BN", "BENCH", "IR", "TAXI", "RESERVE")
        and p.bye_week == ctx.season.current_week
    ]
    if bye_holes:
        return "bye_fill", "Bye-week starter"
    owned = [p for p in roster.players if p.position == pos]
    if not owned:
        return "positional_need", "Fills a roster hole"
    worst = min(owned, key=lambda p: p.projected_points)
    add_pts = float(candidate.get("projected_points") or 0)
    if add_pts >= worst.projected_points + 1.5:
        return "upgrade", "Higher projection this week"
    young_owned = [p for p in owned if p.age is not None]
    if young_owned and add_pts >= worst.projected_points:
        return "upside", "Greater potential"
    if float(candidate.get("roster_fit_multiplier") or 1) >= 1.2:
        return "fit", "Fits a current roster need"
    return "depth", "Adds usable depth"


def _suggested_moves(
    ctx: LeagueContext, roster: Roster, scored: list[dict]
) -> list[dict]:
    moves: list[dict] = []
    used_drops: set[str] = set()
    for row in scored[:6]:
        code, label = _waiver_reason(ctx, roster, row)
        drop = _drop_candidate(roster, str(row.get("position") or ""))
        if drop and drop["player_id"] in used_drops:
            drop = None
        if drop:
            used_drops.add(drop["player_id"])
        moves.append(
            {
                "add": {
                    "player_id": row.get("player_id"),
                    "name": row.get("name"),
                    "position": row.get("position"),
                    "projected_points": row.get("projected_points"),
                },
                "drop": drop,
                "reason": label,
                "reason_code": code,
                "faab_bid": row.get("faab_bid"),
                "score": row.get("score"),
            }
        )
    return moves


class WaiverAssistant:
    async def recommend(
        self,
        ctx: LeagueContext,
        roster: Roster,
        candidates: list[RosterPlayerView],
        *,
        remaining_faab: int | None = None,
        weeks_remaining: int | None = None,
        context: ExternalContext | None = None,
    ) -> RecommendationResult:
        _ = context
        guillotine = (
            ctx.keeper_dynasty.format == "guillotine"
            or ctx.keeper_dynasty.elimination_enabled
        )
        prefer_floor = guillotine and (
            ctx.keeper_dynasty.prefer_floor_waivers or True
        )
        urgency = guillotine_urgency_multiplier(ctx)

        weeks = weeks_remaining or max(
            1, ctx.season.regular_season_weeks - ctx.season.current_week + 1
        )
        # Guillotine values the next cut window more than distant ROS
        horizon = 1 if guillotine and prefer_floor else weeks

        pool = [
            PlayerProjectionPoints(
                p.player_id,
                p.position,
                _effective_points(p, prefer_floor=prefer_floor),
            )
            for p in [*roster.players, *candidates]
        ]
        replacement = compute_replacement_levels(ctx, pool)

        scored: list[dict] = []
        for c in candidates:
            if not player_is_claimable(c, ctx.season.current_season):
                continue
            eff = _effective_points(c, prefer_floor=prefer_floor)
            if eff <= 0 and c.projected_points <= 0:
                continue
            weekly_vor = compute_vor(eff, c.position, replacement)
            ros_vor = weekly_vor * horizon
            fit = _roster_fit_multiplier(
                c, roster, ctx.season.current_week, guillotine=guillotine
            )
            fit *= urgency
            score = ros_vor * fit
            scored.append(
                {
                    "player_id": c.player_id,
                    "name": c.full_name,
                    "position": c.position,
                    "projected_points": c.projected_points,
                    "effective_points": round(eff, 2),
                    "weekly_vor": weekly_vor,
                    "ros_vor": round(ros_vor, 2),
                    "roster_fit_multiplier": round(fit, 2),
                    "score": round(score, 2),
                    "status": c.status,
                    "mode": "guillotine_floor" if prefer_floor else "ros",
                }
            )
        scored.sort(key=lambda x: x["score"], reverse=True)

        n = max(len(scored), 1)
        budget = remaining_faab
        if budget is None and ctx.waivers.type == "faab":
            budget = ctx.waivers.faab_budget or 100
        budget = budget or 100
        faab_aggressiveness = 1.35 if guillotine else 1.0

        for i, row in enumerate(scored):
            scarcity = 1.0 - (i / n)
            frac = faab_budget_fraction(scarcity) * faab_aggressiveness
            frac = min(frac, 0.55)
            row["scarcity_percentile"] = round(scarcity, 3)
            row["faab_bid"] = int(round(frac * budget))

        top = scored[:25]
        moves = _suggested_moves(ctx, roster, top)
        by_add = {m["add"]["player_id"]: m for m in moves}
        for row in top:
            extra = by_add.get(row["player_id"])
            if extra:
                row["reason"] = extra["reason"]
                row["reason_code"] = extra["reason_code"]
                row["drop"] = extra["drop"]
        summary = (
            f"{len(moves)} waiver pickup{'s' if len(moves) != 1 else ''} worth a look."
            if moves
            else "No waiver candidates with positive projections."
        )
        return RecommendationResult(
            config_version_id=ctx.config_version_id,
            summary=summary,
            data={
                "recommendations": top,
                "suggested_moves": moves,
                "remaining_faab": budget,
                "weeks_remaining": weeks,
                "guillotine": guillotine,
                "urgency_multiplier": round(urgency, 3),
            },
        )

    async def run(
        self,
        ctx: LeagueContext,
        roster: Roster,
        stats,
        projections,
        context: ExternalContext,
    ) -> RecommendationResult:
        _ = stats, projections
        return await self.recommend(ctx, roster, [], context=context)
