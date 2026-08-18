"""Format-aware player and position scores.

Redraft / best ball / guillotine: this season only (production, health, depth).
Dynasty: multi-year assets (age, remaining prime, talent/upside, handcuffs).
Keeper: mostly this season, with a keepable-future tilt.
"""

from __future__ import annotations

from app.core.league_context import LeagueContext
from app.engines.base import RosterPlayerView
from app.scoring.engine import league_typical_weekly

SKIP_SLOTS = {
    "FLEX",
    "SUPERFLEX",
    "SUPER_FLEX",
    "SF",
    "Q/W/R/T",
    "QWRT",
    "WRRB_FLEX",
    "REC_FLEX",
    "W/R/T",
    "W/R",
    "W/T",
    "R/T",
    "BN",
    "BENCH",
    "IR",
    "TAXI",
    "RESERVE",
}
CORE = ("QB", "RB", "WR", "TE")
GRADEABLE_POSITIONS = {"QB", "RB", "WR", "TE", "K", "DEF"}

# Typical weekly starter production used to normalize 0–100
_TYPICAL_WEEKLY: dict[str, float] = {
    "QB": 18.0,
    "RB": 13.0,
    "WR": 12.5,
    "TE": 9.5,
    "K": 8.0,
    "DEF": 8.0,
    "FLEX": 12.0,
}


def canonical_position(position: str | None) -> str:
    pos = (position or "FLEX").upper()
    if pos in ("DST", "D/ST", "D"):
        return "DEF"
    return pos


def league_format(ctx: LeagueContext) -> str:
    return (ctx.keeper_dynasty.format or "redraft").lower()


def is_dynasty(ctx: LeagueContext) -> bool:
    return league_format(ctx) == "dynasty"


def is_keeper(ctx: LeagueContext) -> bool:
    return league_format(ctx) == "keeper"


def _slot_key(name: str | None) -> str:
    return (name or "").upper().replace(" ", "").replace("-", "").replace("_", "")


def is_flex_slot(name: str | None) -> bool:
    """True for FLEX / SUPER_FLEX / Q/W/R/T and other combo slots — never grade these."""
    key = _slot_key(name)
    if key in {_slot_key(s) for s in SKIP_SLOTS}:
        return True
    return "FLEX" in key


def superflex_count(ctx: LeagueContext) -> int:
    total = 0
    for key, count in ctx.roster.starting_slots.items():
        compact = _slot_key(key)
        if compact in {"SUPERFLEX", "SF", "Q/W/R/T", "QWRT"}:
            total += int(count or 0)
    return total


def dedicated_slots(ctx: LeagueContext, position: str) -> int:
    pos = canonical_position(position)
    if is_flex_slot(pos):
        return 0
    n = int(ctx.roster.starting_slots.get(pos, 0) or 0)
    if pos == "QB":
        n += superflex_count(ctx)
    return n


def letter_from_score(score: float) -> str:
    if score >= 80:
        return "A"
    if score >= 66:
        return "B"
    if score >= 52:
        return "C"
    if score >= 38:
        return "D"
    return "F"


def player_letter_grade(
    ctx: LeagueContext, player: RosterPlayerView, *, handcuff: bool = False
) -> str:
    return letter_from_score(player_asset_score(ctx, player, handcuff=handcuff))


# Overall Sleeper search_rank cutoffs by position. A TE at overall ~30 is TE2;
# a WR at 30 is a WR2. Using one overall curve made Bowers look mid.
_TALENT_BANDS: dict[str, tuple[int, int, int]] = {
    # (elite_overall, every-week starter, rosterable depth)
    "WR": (20, 55, 130),
    "RB": (18, 50, 140),
    "TE": (42, 95, 180),
    "QB": (32, 75, 150),
    "K": (80, 200, 400),
    "DEF": (80, 200, 400),
}


def talent_score(
    search_rank: int | None,
    position: str,
    ctx: LeagueContext | None = None,
) -> float:
    """0–100 skill/upside from overall rank, scaled by positional scarcity and scoring."""
    pos = canonical_position(position)
    if search_rank is None:
        return 56.0 if pos in ("K", "DEF") else 52.0
    r = max(1, int(search_rank))
    elite, starter, depth = _TALENT_BANDS.get(pos, (24, 70, 160))
    if pos == "TE" and ctx is not None:
        tep = ctx.scoring.te_reception_bonus()
        if tep >= 0.9:
            elite, starter, depth = (24, 65, 145)
        elif tep >= 0.4:
            elite, starter, depth = (32, 80, 160)
    if pos == "QB" and ctx is not None and superflex_count(ctx):
        elite, starter, depth = (24, 60, 130)
    if r <= max(1, elite // 3):
        return 99.0
    if r <= elite:
        t = (r - 1) / max(elite - 1, 1)
        return round(99.0 - t * 8.0, 2)
    if r <= starter:
        t = (r - elite) / max(starter - elite, 1)
        return round(91.0 - t * 18.0, 2)
    if r <= depth:
        t = (r - starter) / max(depth - starter, 1)
        return round(73.0 - t * 23.0, 2)
    return round(max(24.0, 50.0 - (r - depth) * 0.06), 2)


def _weekly_score(points: float, position: str, ctx: LeagueContext | None = None) -> float:
    if ctx is not None:
        typical = league_typical_weekly(ctx, position)
    else:
        typical = _TYPICAL_WEEKLY.get(canonical_position(position), 12.0)
    # Typical starter lands ~78 (solid B), so WR1 / TE1 production can reach A.
    return max(0.0, min(100.0, (points / max(typical, 1.0)) * 78.0))


def remaining_career_score(
    position: str,
    age: int | None,
    *,
    draft_year: int | None = None,
    season: int | None = None,
) -> float:
    """Dynasty remaining-asset value. Young is a feature, not a 'hasn't peaked' penalty."""
    pos = canonical_position(position)
    rookie = bool(draft_year is not None and season is not None and draft_year >= season)
    if age is None:
        return 90.0 if rookie else 72.0
    if pos == "RB":
        if age <= 21:
            return 93.0
        if age <= 23:
            return 96.0
        if age <= 25:
            return 86.0
        if age <= 27:
            return 68.0
        if age <= 29:
            return 48.0
        return 30.0
    if pos in ("WR", "TE"):
        if age <= 22:
            return 97.0
        if age <= 25:
            return 94.0
        if age <= 27:
            return 86.0
        if age <= 30:
            return 70.0
        return 42.0
    if pos == "QB":
        if age <= 25:
            return 97.0
        if age <= 29:
            return 92.0
        if age <= 33:
            return 78.0
        if age <= 36:
            return 58.0
        return 36.0
    return 70.0


def _health_factor(status: str | None) -> float:
    if not status:
        return 1.0
    s = status.lower()
    if s in ("active", "healthy"):
        return 1.0
    if s in ("questionable", "doubtful"):
        return 0.88
    return 0.55


def _remaining_season_weight(ctx: LeagueContext) -> float:
    weeks = max(ctx.season.regular_season_weeks, 1)
    left = max(1, weeks - ctx.season.current_week + 1)
    return 0.85 + 0.15 * (left / weeks)


def handcuff_player_ids(players: list[RosterPlayerView]) -> set[str]:
    return _handcuff_pairs(players)


def _handcuff_pairs(players: list[RosterPlayerView]) -> set[str]:
    """Player IDs that are RB handcuffs (same NFL team, 2+ RBs owned)."""
    by_team: dict[str, list[RosterPlayerView]] = {}
    for p in players:
        if canonical_position(p.position) != "RB" or not p.nfl_team:
            continue
        by_team.setdefault(p.nfl_team.upper(), []).append(p)
    ids: set[str] = set()
    for group in by_team.values():
        if len(group) >= 2:
            ids.update(p.player_id for p in group)
    return ids


def player_asset_score(
    ctx: LeagueContext,
    player: RosterPlayerView,
    *,
    handcuff: bool = False,
) -> float:
    """0–100 value of one player under this league's format."""
    pos = canonical_position(player.position)
    weekly = _weekly_score(player.projected_points, pos, ctx)
    talent = talent_score(player.search_rank, pos, ctx)
    health = _health_factor(player.status)
    fmt = league_format(ctx)
    career = remaining_career_score(
        pos,
        player.age,
        draft_year=player.draft_year,
        season=ctx.season.current_season,
    )
    rookie = bool(
        player.draft_year is not None and player.draft_year >= ctx.season.current_season
    ) or (player.age is not None and player.age <= 21)

    if fmt in ("redraft", "best_ball", "guillotine"):
        score = 0.72 * weekly + 0.28 * talent
        score *= health
        score *= _remaining_season_weight(ctx)
        if handcuff and pos == "RB":
            score += 4.0
        if pos in ("K", "DEF") and player.nfl_team:
            score = max(score, 58.0)
        if pos == "QB" and player.projected_points >= 13:
            score = max(score, 56.0)
        if pos == "TE" and ctx.scoring.te_reception_bonus() >= 0.4:
            score += 3.0 + min(6.0, ctx.scoring.te_reception_bonus() * 4.0)
        if talent >= 90:
            score = max(score, 84.0)
        elif talent >= 84:
            score = max(score, 78.0)
        return round(min(100.0, score), 2)

    if fmt == "keeper":
        score = 0.50 * weekly + 0.28 * talent + 0.22 * career
    else:
        # Dynasty: market talent + remaining years. Do not fail rookies on week-1 volume.
        score = 0.16 * weekly + 0.54 * talent + 0.30 * career
        if handcuff and pos == "RB":
            score += 5.0
        if pos == "QB" and superflex_count(ctx):
            score += 4.0
        if pos == "TE" and ctx.scoring.te_reception_bonus() >= 0.4:
            score += 3.0 + min(6.0, ctx.scoring.te_reception_bonus() * 4.0)
        if pos in ("K", "DEF"):
            score = 0.50 * weekly + 0.50 * talent
            if player.nfl_team:
                score = max(score, 58.0)

    # Elite floors only if the player still has runway (don't A-floor a 37-year-old)
    if talent >= 90 and career >= 72:
        score = max(score, 84.0)
    elif talent >= 84 and career >= 68:
        score = max(score, 78.0)
    if is_dynasty(ctx) and rookie and talent >= 45:
        score = max(score, 64.0)
    elif is_dynasty(ctx) and player.age is not None and player.age <= 22 and talent >= 50:
        score = max(score, 66.0)
    if pos == "QB" and (player.projected_points >= 14 or talent >= 60):
        score = max(score, 62.0)

    score *= 0.70 + 0.30 * health
    return round(min(100.0, max(0.0, score)), 2)


def top_n_at_position(
    players: list[RosterPlayerView], position: str, n: int
) -> list[RosterPlayerView]:
    pos = canonical_position(position)
    at_pos = [p for p in players if canonical_position(p.position) == pos]
    at_pos.sort(key=lambda p: p.projected_points, reverse=True)
    return at_pos[: max(n, 0)]


def position_weekly_scores(
    ctx: LeagueContext, players: list[RosterPlayerView]
) -> dict[str, float]:
    positions = {canonical_position(p.position) for p in players} | {
        canonical_position(s) for s in ctx.roster.starting_slots if not is_flex_slot(s)
    }
    scores: dict[str, float] = {}
    for pos in positions:
        if is_flex_slot(pos) or pos not in GRADEABLE_POSITIONS:
            continue
        n = dedicated_slots(ctx, pos) or 1
        scores[pos] = round(
            sum(p.projected_points for p in top_n_at_position(players, pos, n)), 2
        )
    return scores


def position_asset_scores(
    ctx: LeagueContext, players: list[RosterPlayerView]
) -> dict[str, float]:
    cuffs = _handcuff_pairs(players)
    positions = {canonical_position(p.position) for p in players} | {
        canonical_position(s) for s in ctx.roster.starting_slots if not is_flex_slot(s)
    }
    scores: dict[str, float] = {}
    for pos in positions:
        if is_flex_slot(pos) or pos not in GRADEABLE_POSITIONS:
            continue
        n = dedicated_slots(ctx, pos) or 1
        at_pos = [p for p in players if canonical_position(p.position) == pos]
        at_pos.sort(
            key=lambda p: player_asset_score(ctx, p, handcuff=p.player_id in cuffs),
            reverse=True,
        )
        starters = at_pos[:n]
        bench = at_pos[n:]
        unit = sum(player_asset_score(ctx, p, handcuff=p.player_id in cuffs) for p in starters)
        # Dynasty / superflex: extra QBs and young depth are real assets
        if is_dynasty(ctx) or is_keeper(ctx):
            depth_w = 0.45 if pos == "QB" and superflex_count(ctx) else 0.28
            unit += sum(
                player_asset_score(ctx, p, handcuff=p.player_id in cuffs) * depth_w
                for p in bench[:3]
            )
        elif pos == "RB":
            unit += sum(
                0.15 * player_asset_score(ctx, p, handcuff=p.player_id in cuffs)
                for p in bench[:1]
                if p.player_id in cuffs
            )
        scores[pos] = round(unit / max(n, 1), 2)
    return scores


def _letter(score: float) -> str:
    return letter_from_score(score)


def grade_position(
    ctx: LeagueContext,
    *,
    position: str,
    unit_score: float,
    owned: int,
    slots: int,
    league_samples: list[float],
) -> dict:
    pos = canonical_position(position)
    abs_grade = _letter(unit_score) if owned else "F"
    if league_samples:
        below = sum(1 for s in league_samples if s <= unit_score)
        percentile = (below / max(len(league_samples), 1)) * 100
        if percentile >= 88:
            league_grade = "A"
        elif percentile >= 70:
            league_grade = "B"
        elif percentile >= 45:
            league_grade = "C"
        elif percentile >= 22:
            league_grade = "D"
        else:
            league_grade = "F"
    else:
        percentile = 50.0
        league_grade = abs_grade

    rank = {"A": 4, "B": 3, "C": 2, "D": 1, "F": 0}
    inv = {v: k for k, v in rank.items()}
    if len(league_samples) >= 4:
        blended = rank[league_grade] * 0.55 + rank[abs_grade] * 0.45
        grade = inv[int(round(blended))]
    else:
        grade = abs_grade

    if owned == 0 and slots:
        grade = "F"
    elif slots and owned < slots and pos not in ("K", "DEF"):
        if rank[grade] > 2:
            grade = "C"

    # A real starting DST/K is never an F; a startable QB is not a D/F by default
    if owned and pos in ("K", "DEF") and grade == "F":
        grade = "C"
    if owned and pos == "QB" and grade in ("D", "F") and unit_score >= 52:
        grade = "C"

    return {
        "grade": grade,
        "mode": "dynasty" if is_dynasty(ctx) else ("keeper" if is_keeper(ctx) else "season"),
        "unit_score": round(unit_score, 1),
        "percentile": round(percentile, 1),
        "absolute_grade": abs_grade,
        "league_grade": league_grade,
    }
