"""Roster-aware valuation: needs, surplus, and marginal lineup value."""

from __future__ import annotations

from dataclasses import dataclass, field

from app.core.league_context import LeagueContext
from app.engines.base import ExternalContext, Roster, RosterPlayerView
from app.engines.lineup_optimizer import LineupOptimizer
from app.engines.team_analyzer import TeamAnalyzer, dedicated_slots
from app.scoring.positional_value import position_asset_scores
from app.providers.stats_provider import NullProjectionProvider, NullStatsProvider
from app.scoring.replacement_level import (
    PlayerProjectionPoints,
    compute_replacement_levels,
    compute_vor,
)

BENCH_SLOTS = {"BN", "BENCH", "IR", "TAXI", "RESERVE"}
CORE_POSITIONS = ("QB", "RB", "WR", "TE")


@dataclass
class PositionIntel:
    position: str
    grade: str
    starter_vor: float
    bench_vor: float
    owned: int
    starter_need: int
    surplus_count: int
    need_score: float
    surplus_score: float


@dataclass
class RosterIntel:
    team_id: str
    team_name: str
    grades: dict[str, str]
    positions: dict[str, PositionIntel]
    primary_need: str | None
    primary_surplus: str | None
    needs: list[str]
    surplus: list[str]
    starting_value: float
    bench_value: float
    weekly_projection: float
    fragile: list[str] = field(default_factory=list)
    tradeable: list[dict] = field(default_factory=list)
    players: list[RosterPlayerView] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "team_id": self.team_id,
            "team_name": self.team_name,
            "grades": self.grades,
            "primary_need": self.primary_need,
            "primary_surplus": self.primary_surplus,
            "needs": self.needs,
            "surplus": self.surplus,
            "starting_value": round(self.starting_value, 2),
            "bench_value": round(self.bench_value, 2),
            "weekly_projection": round(self.weekly_projection, 2),
            "fragile": self.fragile,
            "tradeable": self.tradeable,
            "positions": {
                pos: {
                    "grade": p.grade,
                    "starter_vor": p.starter_vor,
                    "bench_vor": p.bench_vor,
                    "owned": p.owned,
                    "starter_need": p.starter_need,
                    "surplus_count": p.surplus_count,
                    "need_score": round(p.need_score, 2),
                    "surplus_score": round(p.surplus_score, 2),
                }
                for pos, p in self.positions.items()
            },
        }


def _is_bench(slot: str) -> bool:
    return slot.upper() in BENCH_SLOTS


def marginal_values(
    roster: Roster,
    replacement: dict[str, float],
) -> list[dict]:
    """How much each player sits above/below replacement on this roster."""
    rows: list[dict] = []
    by_pos: dict[str, list[RosterPlayerView]] = {}
    for p in roster.players:
        if p.position in ("K", "DEF"):
            continue
        by_pos.setdefault(p.position, []).append(p)
    for pos, players in by_pos.items():
        ordered = sorted(players, key=lambda x: x.projected_points, reverse=True)
        repl = replacement.get(pos, 0.0)
        for p in ordered:
            vor = compute_vor(p.projected_points, pos, replacement)
            rows.append(
                {
                    "player_id": p.player_id,
                    "name": p.full_name,
                    "position": pos,
                    "slot": p.slot,
                    "projected_points": p.projected_points,
                    "replacement": repl,
                    "marginal_value": vor,
                    "is_starter": not _is_bench(p.slot),
                }
            )
    rows.sort(key=lambda r: r["marginal_value"], reverse=True)
    return rows


async def analyze_roster(
    ctx: LeagueContext,
    roster: Roster,
    *,
    team_name: str = "",
    league_pool: list[PlayerProjectionPoints] | None = None,
    league_vor_samples: dict[str, list[float]] | None = None,
) -> RosterIntel:
    pool = league_pool or [
        PlayerProjectionPoints(p.player_id, p.position, p.projected_points)
        for p in roster.players
    ]
    replacement = compute_replacement_levels(ctx, pool)
    ext = ExternalContext(league_vor_samples=league_vor_samples or {})
    analyzer = TeamAnalyzer()
    analysis = await analyzer.run(
        ctx,
        roster,
        NullStatsProvider(),
        NullProjectionProvider(),
        ext,
    )
    grades_raw = analysis.data.get("grades") or {}
    grades = {pos: g.get("grade", "C") for pos, g in grades_raw.items()}

    optimizer = LineupOptimizer()
    lineup = await optimizer.run(
        ctx,
        roster,
        NullStatsProvider(),
        NullProjectionProvider(),
        ext,
    )
    weekly = float(lineup.data.get("expected_points") or 0.0)

    assets = position_asset_scores(ctx, roster.players)
    positions: dict[str, PositionIntel] = {}
    for pos in CORE_POSITIONS:
        owned_players = [p for p in roster.players if p.position == pos]
        starter_need = dedicated_slots(ctx, pos)
        owned = len(owned_players)
        starter_vor = float((grades_raw.get(pos) or {}).get("starter_vor") or 0.0)
        bench_vor = float((grades_raw.get(pos) or {}).get("bench_vor") or 0.0)
        surplus_count = max(0, owned - max(starter_need, 1) - 1)
        grade = grades.get(pos, "C")
        # Same letters as the grade chips. A/B are not holes.
        need_score = {"A": 0.0, "B": 0.08, "C": 0.28, "D": 0.78, "F": 1.0}.get(grade, 0.28)
        if starter_need and owned < starter_need:
            need_score = max(need_score, 0.85)
        unit = assets.get(pos, 0.0)
        samples = (league_vor_samples or {}).get(pos) or []
        if samples and grade in ("C", "D", "F"):
            ordered = sorted(samples)
            median = ordered[len(ordered) // 2]
            gap = median - unit
            if gap >= 16:
                need_score = max(need_score, 0.72)
            elif gap >= 8:
                need_score = max(need_score, 0.5)
        if grade in ("A", "B"):
            need_score = min(need_score, 0.15)
        surplus_score = min(1.0, surplus_count * 0.35 + max(0.0, bench_vor) / 20.0)
        extra_quality = sum(
            p.projected_points for p in owned_players if _is_bench(p.slot)
        )
        if extra_quality >= 20:
            surplus_score = max(surplus_score, 0.55)
        if grade in ("D", "F"):
            surplus_score *= 0.25
        positions[pos] = PositionIntel(
            position=pos,
            grade=grade,
            starter_vor=starter_vor,
            bench_vor=bench_vor,
            owned=owned,
            starter_need=starter_need,
            surplus_count=surplus_count,
            need_score=need_score,
            surplus_score=surplus_score,
        )

    letter_rank = {"A": 4, "B": 3, "C": 2, "D": 1, "F": 0}
    weakest = min(
        positions.values(),
        key=lambda x: (letter_rank.get(x.grade, 2), -x.need_score, x.owned),
    )
    needs = [
        p.position
        for p in sorted(positions.values(), key=lambda x: -x.need_score)
        if p.need_score >= 0.55
    ]
    if weakest.position not in needs:
        needs = [weakest.position, *needs]
    surplus = [
        p.position
        for p in sorted(positions.values(), key=lambda x: -x.surplus_score)
        if p.surplus_score >= 0.35
    ]
    fragile = [
        p.full_name
        for p in roster.players
        if not _is_bench(p.slot) and p.status and p.status.lower() not in ("active",)
    ]
    margins = marginal_values(roster, replacement)
    tradeable = [
        m
        for m in margins
        if m["is_starter"] is False and m["marginal_value"] > 0 and m["position"] in surplus
    ][:6]

    starting_value = sum(
        compute_vor(p.projected_points, p.position, replacement)
        for p in roster.players
        if not _is_bench(p.slot)
    )
    bench_value = sum(
        compute_vor(p.projected_points, p.position, replacement) * 0.4
        for p in roster.players
        if _is_bench(p.slot)
    )

    return RosterIntel(
        team_id=roster.team_id,
        team_name=team_name,
        grades=grades,
        positions=positions,
        primary_need=weakest.position,
        primary_surplus=surplus[0] if surplus else None,
        needs=needs,
        surplus=surplus,
        starting_value=starting_value,
        bench_value=bench_value,
        weekly_projection=weekly,
        fragile=fragile,
        tradeable=tradeable,
        players=list(roster.players),
    )
