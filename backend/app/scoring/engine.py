from __future__ import annotations

from app.core.league_context import LeagueContext
from app.schemas.league_config import ScoringConfig

# Typical weekly raw-stat shapes (canonical keys used by the scoring engine)
TYPICAL_RAW_STATS: dict[str, dict[str, float]] = {
    "QB": {"pass_yd": 245, "pass_td": 1.55, "int": 0.7, "rush_yd": 16, "rush_td": 0.15},
    "RB": {"rush_yd": 58, "rush_td": 0.45, "rec": 2.4, "rec_yd": 18, "rec_td": 0.08},
    "WR": {"rec": 5.1, "rec_yd": 64, "rec_td": 0.38, "rush_yd": 3},
    "TE": {"rec": 3.6, "rec_yd": 40, "rec_td": 0.28},
    "K": {"xpm": 2.4, "fgm_30_39": 1.2, "fgm_40_49": 0.55},
    "DEF": {
        "sack": 2.5,
        "def_int": 0.9,
        "fum_rec": 0.55,
        "def_td": 0.14,
        "safe": 0.1,
        "pts_allow_0": 0.18,
    },
}


def _canon_pos(position: str | None) -> str:
    pos = (position or "").upper()
    if pos in ("DST", "D/ST", "D"):
        return "DEF"
    return pos


def compute_points(
    raw_stats: dict[str, float],
    scoring: ScoringConfig,
    *,
    position: str | None = None,
) -> float:
    """Apply this league's multipliers, bonuses, and TE premium to raw stats."""
    total = 0.0
    for stat_key, value in raw_stats.items():
        try:
            numeric = float(value)
        except (TypeError, ValueError):
            continue
        total += numeric * scoring.get_multiplier(stat_key)
    for rule in scoring.custom_rules:
        if rule.applies(raw_stats):
            total += rule.bonus
    # Older projection rows may store receptions but omit bonus_rec_te.
    if _canon_pos(position) == "TE":
        bonus = scoring.te_reception_bonus()
        already = float(raw_stats.get("bonus_rec_te") or raw_stats.get("rec_te") or 0)
        if bonus and abs(already) < 1e-9:
            recs = float(raw_stats.get("rec") or 0)
            total += recs * bonus
    return round(total, 2)


def compute_points_for_league(
    ctx: LeagueContext,
    raw_stats: dict[str, float],
    *,
    position: str | None = None,
) -> float:
    return compute_points(raw_stats, ctx.scoring, position=position)


def league_typical_weekly(ctx: LeagueContext, position: str) -> float:
    """Expected weekly points for a typical starter under this league's scoring."""
    pos = _canon_pos(position) or "WR"
    stats = dict(TYPICAL_RAW_STATS.get(pos) or TYPICAL_RAW_STATS["WR"])
    pts = compute_points(stats, ctx.scoring, position=pos)
    return max(pts, 1.0)


def league_replacement_weekly(ctx: LeagueContext, position: str) -> float:
    """Replacement-level weekly points (about 68% of a typical starter) in this scoring."""
    return round(league_typical_weekly(ctx, position) * 0.68, 2)
