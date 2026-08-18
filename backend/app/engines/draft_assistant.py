"""Draft assistant — best available VOR, positional runs, tier breaks."""

from __future__ import annotations

from statistics import median

from app.core.league_context import LeagueContext
from app.engines.base import ExternalContext, RecommendationResult, Roster, RosterPlayerView
from app.scoring.replacement_level import (
    PlayerProjectionPoints,
    compute_replacement_levels,
    compute_vor,
)


def detect_positional_run(
    recent_picks: list[str],
    *,
    window: int = 5,
    threshold: float = 0.6,
) -> dict | None:
    if not recent_picks:
        return None
    windowed = recent_picks[-window:]
    if len(windowed) < 3:
        return None
    counts: dict[str, int] = {}
    for pos in windowed:
        counts[pos] = counts.get(pos, 0) + 1
    top_pos, top_n = max(counts.items(), key=lambda x: x[1])
    share = top_n / len(windowed)
    if share >= threshold:
        return {"position": top_pos, "share": round(share, 2), "window": len(windowed)}
    return None


def detect_tier_breaks(
    sorted_vors: list[tuple[str, float]],
    *,
    gap_factor: float = 1.5,
) -> list[int]:
    """Return indices (into sorted_vors) that start a new tier via gap detection."""
    if len(sorted_vors) < 3:
        return []
    gaps = [
        sorted_vors[i][1] - sorted_vors[i + 1][1] for i in range(len(sorted_vors) - 1)
    ]
    med = median(gaps) if gaps else 0
    if med <= 0:
        return []
    breaks = []
    for i, gap in enumerate(gaps):
        if gap > gap_factor * med:
            breaks.append(i + 1)  # next player starts new tier
    return breaks


class DraftAssistant:
    async def recommend(
        self,
        ctx: LeagueContext,
        *,
        available: list[RosterPlayerView],
        roster: Roster,
        recent_pick_positions: list[str] | None = None,
        context: ExternalContext | None = None,
    ) -> RecommendationResult:
        _ = context
        pool = [
            PlayerProjectionPoints(p.player_id, p.position, p.projected_points)
            for p in [*available, *roster.players]
        ]
        replacement = compute_replacement_levels(ctx, pool)

        # Down-weight positions already deep on roster
        starter_need: dict[str, int] = dict(ctx.roster.starting_slots)
        owned_counts: dict[str, int] = {}
        for p in roster.players:
            owned_counts[p.position] = owned_counts.get(p.position, 0) + 1

        ranked: list[dict] = []
        for p in available:
            vor = compute_vor(p.projected_points, p.position, replacement)
            need = starter_need.get(p.position, 0)
            owned = owned_counts.get(p.position, 0)
            # Soft need multiplier
            if owned < need:
                mult = 1.15
            elif owned < need + 2:
                mult = 1.0
            else:
                mult = 0.75
            score = vor * mult
            ranked.append(
                {
                    "player_id": p.player_id,
                    "name": p.full_name,
                    "position": p.position,
                    "projected_points": p.projected_points,
                    "vor": vor,
                    "need_multiplier": mult,
                    "score": round(score, 2),
                }
            )
        ranked.sort(key=lambda x: x["score"], reverse=True)

        by_pos: dict[str, list[tuple[str, float]]] = {}
        for row in ranked:
            by_pos.setdefault(row["position"], []).append((row["player_id"], row["vor"]))

        tier_warnings: list[dict] = []
        for pos, series in by_pos.items():
            breaks = detect_tier_breaks(series)
            if breaks and owned_counts.get(pos, 0) < starter_need.get(pos, 0) + 1:
                # About to be last pick before a tier break at a needed position
                idx = breaks[0]
                if idx <= 2:
                    tier_warnings.append(
                        {
                            "position": pos,
                            "break_after_rank": idx,
                            "message": (
                                f"Tier break imminent at {pos} — "
                                f"only {idx} player(s) left in current tier."
                            ),
                        }
                    )

        run = detect_positional_run(recent_pick_positions or [])
        top = ranked[:10]
        summary = (
            f"Best available: {top[0]['name']} ({top[0]['position']}, VOR {top[0]['vor']})"
            if top
            else "No players available."
        )
        if run:
            summary += (
                f" Warning: {run['position']} run "
                f"({run['share']:.0%} of last {run['window']})."
            )
        if tier_warnings:
            summary += f" {tier_warnings[0]['message']}"

        return RecommendationResult(
            config_version_id=ctx.config_version_id,
            summary=summary,
            data={
                "best_available": top,
                "positional_run": run,
                "tier_warnings": tier_warnings,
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
        return await self.recommend(ctx, available=[], roster=roster, context=context)
