from __future__ import annotations

from copy import deepcopy

from app.core.league_context import LeagueContext
from app.engines.base import (
    ExternalContext,
    PlayerStatsProvider,
    ProjectionProvider,
    RecommendationResult,
    Roster,
    RosterPlayerView,
)

LOCKED_STATUSES = {"injured_reserve", "out", "inactive", "suspended"}
BENCH_SLOTS = {"BN", "BENCH", "IR", "TAXI", "RESERVE"}


def _sort_key(player: RosterPlayerView, mode: str, z: float = 0.75) -> float:
    mean = player.projected_points
    std = player.stddev
    if std is None:
        if player.floor_points is not None and player.ceiling_points is not None:
            std = max((player.ceiling_points - player.floor_points) / 2.0, 0.0)
        else:
            std = 0.0
    if mode == "floor":
        return mean - z * std
    if mode == "ceiling":
        return mean + z * std
    return mean


def _eligible_for_slot(player: RosterPlayerView, slot: str, ctx: LeagueContext) -> bool:
    if slot in ("FLEX", "WRRB_FLEX", "REC_FLEX"):
        return player.position in ctx.roster.flex_eligible
    if slot in ("SUPERFLEX", "SUPER_FLEX", "Q/W/R/T"):
        return player.position in ctx.roster.superflex_eligible
    if slot in ("BN", "BENCH", "IR", "TAXI"):
        return True
    return player.position == slot


def _player_brief(player: RosterPlayerView, slot: str | None = None) -> dict:
    return {
        "player_id": player.player_id,
        "name": player.full_name,
        "position": player.position,
        "slot": slot or player.slot,
        "projected_points": round(player.projected_points, 2),
        "status": player.status,
        "bye_week": player.bye_week,
    }


def weekly_lineup_changes(roster: Roster, optimized: dict) -> dict:
    """Diff current starter slots vs the optimal set for this roster week."""
    current = [p for p in roster.players if p.slot.upper() not in BENCH_SLOTS]
    current_ids = {p.player_id for p in current}
    by_id = {p.player_id: p for p in roster.players}
    opt_slot: dict[str, str] = {}
    for slot, rows in (optimized.get("lineup") or {}).items():
        for row in rows:
            opt_slot[str(row.get("player_id"))] = slot
    opt_ids = set(opt_slot)
    sit = [p for p in current if p.player_id not in opt_ids]
    start = [by_id[pid] for pid in opt_ids if pid not in current_ids and pid in by_id]
    used_sit: set[str] = set()
    changes: list[dict] = []

    def sit_reason(player: RosterPlayerView) -> str:
        status = (player.status or "").lower()
        if status and status not in ("active", "healthy"):
            return f"{player.full_name} is {player.status}"
        if player.bye_week is not None and player.bye_week == roster.week:
            return f"{player.full_name} is on bye"
        return "Lower projection this week"

    for incoming in sorted(start, key=lambda p: -p.projected_points):
        same = [
            s
            for s in sit
            if s.player_id not in used_sit and s.position == incoming.position
        ]
        outgoing = same[0] if same else next(
            (s for s in sit if s.player_id not in used_sit), None
        )
        if outgoing:
            used_sit.add(outgoing.player_id)
            changes.append(
                {
                    "action": "swap",
                    "start": _player_brief(incoming, opt_slot.get(incoming.player_id)),
                    "sit": _player_brief(outgoing, outgoing.slot),
                    "reason": sit_reason(outgoing)
                    if (outgoing.status or "").lower() not in ("active", "healthy", "")
                    or outgoing.bye_week == roster.week
                    else "Higher projection this week",
                    "delta": round(incoming.projected_points - outgoing.projected_points, 2),
                }
            )
        else:
            changes.append(
                {
                    "action": "start",
                    "start": _player_brief(incoming, opt_slot.get(incoming.player_id)),
                    "sit": None,
                    "reason": "Higher projection this week",
                    "delta": round(incoming.projected_points, 2),
                }
            )
    for outgoing in sit:
        if outgoing.player_id in used_sit:
            continue
        changes.append(
            {
                "action": "sit",
                "start": None,
                "sit": _player_brief(outgoing, outgoing.slot),
                "reason": sit_reason(outgoing),
                "delta": round(-outgoing.projected_points, 2),
            }
        )
    current_pts = sum(p.projected_points for p in current)
    opt_pts = float(optimized.get("expected_points") or 0.0)
    return {
        "week": roster.week,
        "changes": changes,
        "current_points": round(current_pts, 2),
        "optimized_points": round(opt_pts, 2),
    }


class LineupOptimizer:
    async def run(
        self,
        ctx: LeagueContext,
        roster: Roster,
        stats: PlayerStatsProvider,
        projections: ProjectionProvider,
        context: ExternalContext,
        *,
        mode: str = "expected_value",
    ) -> RecommendationResult:
        _ = stats, projections
        risk_mode = mode
        if mode == "expected_value":
            risk_mode = "expected_value"
        elif mode == "floor":
            risk_mode = "floor"
        elif mode == "ceiling":
            risk_mode = "ceiling"

        # Underdog/favorite can flip floor/ceiling preference when odds provided
        if context.spread is not None and mode == "expected_value":
            if context.underdog:
                risk_mode = "ceiling"
            else:
                risk_mode = "floor"

        available = [
            p
            for p in roster.players
            if (p.status or "active").lower() not in LOCKED_STATUSES
            and p.bye_week != roster.week
            and p.slot.upper() not in ("IR",)
        ]
        available.sort(key=lambda p: _sort_key(p, risk_mode), reverse=True)

        slot_plan: list[str] = []
        for slot, count in ctx.roster.starting_slots.items():
            slot_plan.extend([slot] * count)

        # Fill single-position slots before FLEX/SUPERFLEX
        slot_plan.sort(
            key=lambda s: (s in ("FLEX", "SUPERFLEX", "SUPER_FLEX", "Q/W/R/T", "WRRB_FLEX", "REC_FLEX"), s)
        )

        lineup: dict[str, list[RosterPlayerView]] = {s: [] for s in ctx.roster.starting_slots}
        used: set[str] = set()

        for slot in slot_plan:
            candidates = [
                p
                for p in available
                if p.player_id not in used and _eligible_for_slot(p, slot, ctx)
            ]
            candidates.sort(key=lambda p: _sort_key(p, risk_mode), reverse=True)
            if not candidates:
                continue
            chosen = candidates[0]
            lineup.setdefault(slot, []).append(chosen)
            used.add(chosen.player_id)

        next_best: dict[str, list[dict]] = {}
        for slot in ctx.roster.starting_slots:
            alts = [
                p
                for p in available
                if p.player_id not in used and _eligible_for_slot(p, slot, ctx)
            ]
            alts.sort(key=lambda p: _sort_key(p, risk_mode), reverse=True)
            next_best[slot] = [
                {
                    "player_id": p.player_id,
                    "name": p.full_name,
                    "projected_points": round(_sort_key(p, risk_mode), 2),
                }
                for p in alts[:3]
            ]

        expected = 0.0
        serialized: dict[str, list[dict]] = {}
        for slot, players in lineup.items():
            serialized[slot] = []
            for p in players:
                pts = round(_sort_key(p, risk_mode), 2)
                expected += pts
                serialized[slot].append(
                    {
                        "player_id": p.player_id,
                        "name": p.full_name,
                        "position": p.position,
                        "projected_points": pts,
                    }
                )

        opt_data = {
            "lineup": serialized,
            "next_best": next_best,
            "expected_points": round(expected, 2),
            "mode": mode,
            "unused": [
                {
                    "player_id": p.player_id,
                    "name": p.full_name,
                    "position": p.position,
                    "projected_points": round(p.projected_points, 2),
                }
                for p in available
                if p.player_id not in used
            ],
        }
        weekly = weekly_lineup_changes(roster, opt_data)
        opt_data.update(weekly)
        if weekly["changes"]:
            summary = (
                f"Week {roster.week}: {len(weekly['changes'])} lineup change"
                f"{'s' if len(weekly['changes']) != 1 else ''} "
                f"({weekly['current_points']:.1f} → {weekly['optimized_points']:.1f})."
            )
        else:
            summary = f"Week {roster.week}: no lineup changes recommended."
        return RecommendationResult(
            config_version_id=ctx.config_version_id,
            summary=summary,
            data=opt_data,
        )


def lineup_is_valid(ctx: LeagueContext, lineup: dict[str, list[RosterPlayerView]]) -> bool:
    """Property helper: lineup must satisfy roster slot counts and eligibility."""
    counts = deepcopy(dict(ctx.roster.starting_slots))
    seen: set[str] = set()
    for slot, required in ctx.roster.starting_slots.items():
        players = lineup.get(slot, [])
        if len(players) > required:
            return False
        for p in players:
            if p.player_id in seen:
                return False
            if not _eligible_for_slot(p, slot, ctx):
                return False
            seen.add(p.player_id)
            counts[slot] = counts.get(slot, 0) - 1
    return True
