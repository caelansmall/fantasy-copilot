"""Versioned ranking formulas for proactive recommendations."""

from __future__ import annotations

RANK_FORMULA_VERSION = "v1"


def clamp(value: float, lo: float = 0.0, hi: float = 1.0) -> float:
    return max(lo, min(hi, value))


def fairness_score(give_value: float, receive_value: float) -> float:
    """100 = perfectly even generic value; penalize imbalance."""
    denom = max(abs(give_value) + abs(receive_value), 1.0)
    gap = abs(receive_value - give_value) / denom
    return round(100 * clamp(1.0 - gap * 1.6), 1)


def team_benefit_score(*, weekly_delta: float, need_filled: bool, surplus_spent: bool) -> float:
    base = 50 + weekly_delta * 8
    if need_filled:
        base += 12
    if surplus_spent:
        base += 6
    return round(clamp(base, 0, 100), 1)


def acceptance_probability(
    *,
    fairness: float,
    partner_weekly_delta: float,
    partner_need_filled: bool,
) -> float:
    p = 0.25 + (fairness / 100) * 0.35
    if partner_weekly_delta >= 0:
        p += min(0.2, partner_weekly_delta * 0.04)
    else:
        p -= min(0.25, abs(partner_weekly_delta) * 0.05)
    if partner_need_filled:
        p += 0.12
    return round(clamp(p), 3)


def trade_recommendation_score(
    *,
    championship_delta: float,
    playoff_delta: float,
    weekly_delta: float,
    roster_fit: float,
    acceptance: float,
) -> float:
    """
    Trade Score =
      40% championship probability improvement
      25% playoff probability improvement
      15% expected weekly point improvement
      10% roster fit
      10% acceptance probability
    """
    champ = clamp(championship_delta / 0.08)
    playoff = clamp(playoff_delta / 0.12)
    weekly = clamp(weekly_delta / 6.0)
    score = (
        0.40 * champ
        + 0.25 * playoff
        + 0.15 * weekly
        + 0.10 * clamp(roster_fit)
        + 0.10 * clamp(acceptance)
    )
    return round(100 * score, 1)


def waiver_recommendation_score(*, weekly_delta: float, fit: float, faab_frac: float) -> float:
    value = clamp(weekly_delta / 5.0) * 0.7 + clamp(fit) * 0.3
    # Prefer cheaper claims slightly
    value *= 1.0 - min(0.15, faab_frac * 0.2)
    return round(100 * value, 1)


def lineup_recommendation_score(*, weekly_delta: float) -> float:
    return round(100 * clamp(weekly_delta / 4.0), 1)


def recommendation_label(score: float) -> str:
    if score >= 80:
        return "strongly_recommended"
    if score >= 60:
        return "recommended"
    if score >= 40:
        return "consider"
    return "low_priority"
