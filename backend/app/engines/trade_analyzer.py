"""Trade analyzer — redraft by default; dynasty mode behind feature flag."""

from __future__ import annotations

from datetime import date

from app.core.league_context import LeagueContext
from app.engines.base import ExternalContext, RecommendationResult, Roster, RosterPlayerView
from app.scoring.age_curves import draft_capital_value, get_age_curve_model
from app.scoring.replacement_level import (
    PlayerProjectionPoints,
    compute_replacement_levels,
    compute_vor,
)

# Grade → positional need multiplier for incoming assets
_NEED_MULTIPLIER = {
    "A": 0.9,
    "B": 1.0,
    "C": 1.1,
    "D": 1.2,
    "F": 1.3,
}


def _player_map(roster: Roster) -> dict[str, RosterPlayerView]:
    return {p.player_id: p for p in roster.players}


def _estimate_age(player: RosterPlayerView, birthdate: date | None, season: int) -> int | None:
    if birthdate is not None:
        return season - birthdate.year
    # Heuristic fallback from name metadata not available — unknown
    _ = player
    return None


def _side_value(
    ctx: LeagueContext,
    players: list[RosterPlayerView],
    replacement: dict[str, float],
    grades: dict[str, str],
    *,
    dynasty: bool,
    picks: list[int],
    birthdates: dict[str, date | None],
) -> tuple[float, list[dict]]:
    details: list[dict] = []
    total = 0.0
    curve = get_age_curve_model()
    for p in players:
        vor = compute_vor(p.projected_points, p.position, replacement)
        need = _NEED_MULTIPLIER.get(grades.get(p.position, "C"), 1.0)
        if dynasty:
            age = _estimate_age(p, birthdates.get(p.player_id), ctx.season.current_season)
            decay = curve.age_decay(p.position, age)
            value = vor * decay
        else:
            value = vor * need
        total += value
        details.append(
            {
                "player_id": p.player_id,
                "name": p.full_name,
                "position": p.position,
                "vor": vor,
                "value": round(value, 2),
                "need_multiplier": need if not dynasty else None,
            }
        )
    if dynasty:
        for rnd in picks:
            cap = draft_capital_value(rnd)
            total += cap
            details.append(
                {
                    "player_id": None,
                    "name": f"Rookie pick R{rnd}",
                    "position": "PICK",
                    "vor": 0.0,
                    "value": cap,
                    "need_multiplier": None,
                }
            )
    return round(total, 2), details


class TradeAnalyzer:
    async def analyze(
        self,
        ctx: LeagueContext,
        *,
        your_roster: Roster,
        their_roster: Roster | None,
        give_players: list[RosterPlayerView],
        receive_players: list[RosterPlayerView],
        your_grades: dict[str, str],
        their_grades: dict[str, str] | None = None,
        give_picks: list[int] | None = None,
        receive_picks: list[int] | None = None,
        birthdates: dict[str, date | None] | None = None,
        enable_dynasty: bool = False,
        context: ExternalContext | None = None,
    ) -> RecommendationResult:
        _ = their_roster, context
        pool = [
            PlayerProjectionPoints(p.player_id, p.position, p.projected_points)
            for p in [*your_roster.players, *give_players, *receive_players]
        ]
        if their_roster:
            pool.extend(
                PlayerProjectionPoints(p.player_id, p.position, p.projected_points)
                for p in their_roster.players
            )
        replacement = compute_replacement_levels(ctx, pool)
        dynasty = enable_dynasty and ctx.keeper_dynasty.format == "dynasty"
        bdays = birthdates or {}

        give_val, give_details = _side_value(
            ctx,
            give_players,
            replacement,
            your_grades,
            dynasty=dynasty,
            picks=give_picks or [],
            birthdates=bdays,
        )
        # Incoming valued against *your* positional needs
        recv_val, recv_details = _side_value(
            ctx,
            receive_players,
            replacement,
            your_grades,
            dynasty=dynasty,
            picks=receive_picks or [],
            birthdates=bdays,
        )
        # Also report counterparty perspective when grades provided
        their_give = their_recv = None
        if their_grades is not None:
            their_give, _ = _side_value(
                ctx,
                receive_players,
                replacement,
                their_grades,
                dynasty=dynasty,
                picks=receive_picks or [],
                birthdates=bdays,
            )
            their_recv, _ = _side_value(
                ctx,
                give_players,
                replacement,
                their_grades,
                dynasty=dynasty,
                picks=give_picks or [],
                birthdates=bdays,
            )

        differential = round(recv_val - give_val, 2)
        if differential > 1.5:
            verdict = "accept"
            rationale = (
                f"You gain about {differential:.1f} value units. "
                f"Incoming assets fit your roster needs better than what you send out."
            )
        elif differential < -1.5:
            verdict = "decline"
            rationale = (
                f"You lose about {abs(differential):.1f} value units. "
                f"Ask for more or target a weaker position for the other side."
            )
        else:
            verdict = "neutral"
            rationale = "Trade is roughly even on league-adjusted value."

        mode = "dynasty" if dynasty else "redraft"
        return RecommendationResult(
            config_version_id=ctx.config_version_id,
            summary=f"{verdict.title()} ({mode}): {rationale}",
            data={
                "mode": mode,
                "verdict": verdict,
                "differential": differential,
                "your_give_value": give_val,
                "your_receive_value": recv_val,
                "give_details": give_details,
                "receive_details": recv_details,
                "your_positional_grades": your_grades,
                "their_perspective": {
                    "give_value": their_give,
                    "receive_value": their_recv,
                }
                if their_grades is not None
                else None,
                "rationale": rationale,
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
        # Protocol shim — prefer analyze() with explicit sides
        return RecommendationResult(
            config_version_id=ctx.config_version_id,
            summary="Provide give/receive player lists via /trades/analyze",
            data={"players_on_roster": [p.player_id for p in roster.players]},
        )
