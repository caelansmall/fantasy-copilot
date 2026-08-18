"""Position-specific age-decay curves for dynasty valuation (versioned model)."""

from __future__ import annotations

from dataclasses import dataclass

# model_version lets curves swap without code changes to callers
DEFAULT_MODEL_VERSION = "age-curve-v1"

# Decay multipliers by age for each position. Missing ages interpolate from neighbors.
# RB peak early (~24-25), steep drop after 27; WR later; QB latest.
_AGE_CURVES: dict[str, dict[int, float]] = {
    "RB": {
        21: 0.95,
        22: 1.0,
        23: 1.0,
        24: 1.0,
        25: 0.95,
        26: 0.85,
        27: 0.7,
        28: 0.55,
        29: 0.4,
        30: 0.28,
        31: 0.18,
        32: 0.12,
    },
    "WR": {
        21: 0.85,
        22: 0.95,
        23: 1.0,
        24: 1.0,
        25: 1.0,
        26: 0.98,
        27: 0.92,
        28: 0.85,
        29: 0.75,
        30: 0.62,
        31: 0.5,
        32: 0.38,
        33: 0.28,
    },
    "TE": {
        21: 0.75,
        22: 0.85,
        23: 0.95,
        24: 1.0,
        25: 1.0,
        26: 0.98,
        27: 0.92,
        28: 0.85,
        29: 0.75,
        30: 0.62,
        31: 0.5,
        32: 0.4,
    },
    "QB": {
        21: 0.8,
        22: 0.9,
        23: 0.95,
        24: 1.0,
        25: 1.0,
        26: 1.0,
        27: 0.98,
        28: 0.95,
        29: 0.92,
        30: 0.88,
        31: 0.82,
        32: 0.75,
        33: 0.68,
        34: 0.6,
        35: 0.5,
    },
}

# Historical rookie-pick capital values by round (relative units)
ROOKIE_PICK_VALUE_BY_ROUND: dict[int, float] = {
    1: 28.0,
    2: 14.0,
    3: 7.0,
    4: 3.5,
    5: 1.5,
}


@dataclass(frozen=True)
class AgeCurveModel:
    model_version: str
    curves: dict[str, dict[int, float]]

    def age_decay(self, position: str, age: int | None) -> float:
        if age is None:
            return 0.85
        curve = self.curves.get(position) or self.curves.get("WR", {})
        if not curve:
            return 0.85
        if age in curve:
            return curve[age]
        ages = sorted(curve)
        if age < ages[0]:
            return curve[ages[0]]
        if age > ages[-1]:
            return max(curve[ages[-1]] * 0.7, 0.05)
        # linear interpolate
        lo = max(a for a in ages if a < age)
        hi = min(a for a in ages if a > age)
        t = (age - lo) / (hi - lo)
        return curve[lo] + t * (curve[hi] - curve[lo])


def get_age_curve_model(model_version: str = DEFAULT_MODEL_VERSION) -> AgeCurveModel:
    _ = model_version  # only one version shipped; swap table here later
    return AgeCurveModel(model_version=DEFAULT_MODEL_VERSION, curves=_AGE_CURVES)


def draft_capital_value(round_no: int) -> float:
    if round_no in ROOKIE_PICK_VALUE_BY_ROUND:
        return ROOKIE_PICK_VALUE_BY_ROUND[round_no]
    if round_no < 1:
        return ROOKIE_PICK_VALUE_BY_ROUND[1]
    return max(0.5, 3.5 / round_no)
