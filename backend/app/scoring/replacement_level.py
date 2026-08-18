from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass

from app.core.league_context import LeagueContext
from app.schemas.league_config import RosterConfig


@dataclass(frozen=True)
class PlayerProjectionPoints:
    player_id: str
    position: str
    projected_points: float


def starting_slots_for_position(position: str, roster: RosterConfig) -> float:
    """Count dedicated starters plus fractional FLEX/SUPERFLEX share for a position."""
    dedicated = float(roster.starting_slots.get(position, 0))
    flex = float(roster.starting_slots.get("FLEX", 0))
    if flex and position in roster.flex_eligible:
        # Equal share among FLEX-eligible positions when historical usage is unavailable
        dedicated += flex / max(len(roster.flex_eligible), 1)
    sflex = float(
        roster.starting_slots.get("SUPERFLEX", 0)
        or roster.starting_slots.get("SUPER_FLEX", 0)
        or roster.starting_slots.get("Q/W/R/T", 0)
    )
    if sflex and position in roster.superflex_eligible:
        dedicated += sflex / max(len(roster.superflex_eligible), 1)
    return dedicated


def compute_replacement_levels(
    ctx: LeagueContext,
    player_projections: Iterable[PlayerProjectionPoints],
) -> dict[str, float]:
    """
    replacement_rank[position] = teams_in_league * starting_slots_for_position(...)
    Replacement value = projected points of player ranked at replacement_rank + 1.
    """
    by_pos: dict[str, list[float]] = {}
    for p in player_projections:
        by_pos.setdefault(p.position, []).append(p.projected_points)

    levels: dict[str, float] = {}
    teams = ctx.season.teams_in_league
    for position, scores in by_pos.items():
        scores_sorted = sorted(scores, reverse=True)
        rank = int(teams * starting_slots_for_position(position, ctx.roster))
        idx = min(rank, max(len(scores_sorted) - 1, 0))
        levels[position] = scores_sorted[idx] if scores_sorted else 0.0
    return levels


def compute_vor(
    projected_points: float,
    position: str,
    replacement_levels: dict[str, float],
) -> float:
    return round(projected_points - replacement_levels.get(position, 0.0), 2)
