from __future__ import annotations

from collections import defaultdict

from app.core.league_context import LeagueContext
from app.engines.base import (
    ExternalContext,
    PlayerStatsProvider,
    ProjectionProvider,
    RecommendationResult,
    Roster,
    RosterPlayerView,
)
from app.scoring.positional_value import (
    GRADEABLE_POSITIONS,
    canonical_position,
    dedicated_slots,
    grade_position,
    is_dynasty,
    is_flex_slot,
    league_format,
    position_asset_scores,
    position_weekly_scores,
)
from app.scoring.replacement_level import (
    PlayerProjectionPoints,
    compute_replacement_levels,
    compute_vor,
)

BENCH_WEIGHT = 0.4


def position_unit_scores(
    ctx: LeagueContext, players: list[RosterPlayerView]
) -> dict[str, float]:
    """Weekly starter-unit points (used by needs / tests)."""
    return position_weekly_scores(ctx, players)


class TeamAnalyzer:
    async def run(
        self,
        ctx: LeagueContext,
        roster: Roster,
        stats: PlayerStatsProvider,
        projections: ProjectionProvider,
        context: ExternalContext,
    ) -> RecommendationResult:
        _ = stats, projections
        pool = [
            PlayerProjectionPoints(
                p.player_id, canonical_position(p.position), p.projected_points
            )
            for p in roster.players
        ]
        replacement = compute_replacement_levels(ctx, pool)
        pos_starter_vor: dict[str, float] = defaultdict(float)
        pos_bench_vor: dict[str, float] = defaultdict(float)
        bye_collisions: list[dict] = []
        injury_flags: list[dict] = []
        by_pos_bye: dict[tuple[str, int], list[str]] = defaultdict(list)

        weekly = position_weekly_scores(ctx, roster.players)
        assets = position_asset_scores(ctx, roster.players)
        mode = league_format(ctx)

        for player in roster.players:
            pos = canonical_position(player.position)
            vor = compute_vor(player.projected_points, pos, replacement)
            if player.slot.upper() in ("BN", "BENCH", "IR", "TAXI", "RESERVE"):
                pos_bench_vor[pos] += vor * BENCH_WEIGHT
            else:
                pos_starter_vor[pos] += vor
                if player.bye_week is not None:
                    by_pos_bye[(pos, player.bye_week)].append(player.full_name)
                if player.status and player.status.lower() != "active":
                    injury_flags.append(
                        {
                            "player_id": player.player_id,
                            "name": player.full_name,
                            "status": player.status,
                            "position": pos,
                        }
                    )

        for (position, bye_week), names in by_pos_bye.items():
            if len(names) >= 2:
                bye_collisions.append(
                    {"position": position, "bye_week": bye_week, "players": names}
                )

        grades: dict[str, dict] = {}
        positions = sorted(set(assets) | {canonical_position(p.position) for p in roster.players})
        for position in positions:
            if is_flex_slot(position) or position not in GRADEABLE_POSITIONS:
                continue
            slots = dedicated_slots(ctx, position)
            owned = sum(1 for p in roster.players if canonical_position(p.position) == position)
            unit = assets.get(position, 0.0)
            samples = list(context.league_vor_samples.get(position) or [])
            graded = grade_position(
                ctx,
                position=position,
                unit_score=unit,
                owned=owned,
                slots=slots,
                league_samples=samples,
            )
            grades[position] = {
                **graded,
                "starter_vor": round(pos_starter_vor.get(position, 0.0), 2),
                "bench_vor": round(pos_bench_vor.get(position, 0.0), 2),
                "starter_points": weekly.get(position, 0.0),
            }

        weak = [f"{pos} ({g['grade']})" for pos, g in grades.items() if g["grade"] in ("D", "F")]
        horizon = "dynasty outlook" if is_dynasty(ctx) else "this season"
        summary = f"Team looks balanced across positions for {horizon}."
        if weak:
            summary = f"Weak spots ({horizon}): {', '.join(weak)}."
        if bye_collisions:
            summary += f" Bye collisions flagged at {len(bye_collisions)} position/week(s)."
        if injury_flags:
            summary += f" {len(injury_flags)} starter injury concern(s)."

        return RecommendationResult(
            config_version_id=ctx.config_version_id,
            summary=summary.strip(),
            data={
                "grades": grades,
                "grade_mode": mode,
                "bye_collisions": bye_collisions,
                "injury_flags": injury_flags,
                "replacement_levels": replacement,
            },
        )
