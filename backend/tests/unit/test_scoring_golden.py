"""Golden-file scoring tests — release gate for point calculations."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.schemas.league_config import CustomScoringRule, ScoringConfig
from app.scoring.engine import compute_points
from app.scoring.presets import HALF_PPR_MULTIPLIERS, PPR_MULTIPLIERS, STANDARD_MULTIPLIERS

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "scoring"

RAW_STATS = {
    "pass_yd": 275,
    "pass_td": 2,
    "int": 1,
    "rush_yd": 40,
    "rush_td": 0,
    "rec": 5,
    "rec_yd": 60,
    "rec_td": 1,
    "fum_lost": 0,
}


@pytest.mark.parametrize(
    ("multipliers", "expected"),
    [
        (STANDARD_MULTIPLIERS, 33.0),
        (HALF_PPR_MULTIPLIERS, 35.5),
        (PPR_MULTIPLIERS, 38.0),
    ],
)
def test_scoring_formats_smoke(multipliers, expected):
    scoring = ScoringConfig(multipliers=multipliers)
    assert compute_points(RAW_STATS, scoring) == expected


def test_golden_file_suite():
    golden_path = FIXTURES / "golden_points.json"
    data = json.loads(golden_path.read_text(encoding="utf-8"))
    for case in data["cases"]:
        scoring = ScoringConfig(
            multipliers=case["multipliers"],
            custom_rules=[
                CustomScoringRule.model_validate(r) for r in case.get("custom_rules", [])
            ],
        )
        got = compute_points(case["raw_stats"], scoring)
        assert got == pytest.approx(case["expected_points"]), case["name"]


def test_unrecognized_stat_key_contributes_zero(caplog):
    scoring = ScoringConfig(multipliers={"rec": 1.0})
    with caplog.at_level("WARNING"):
        pts = compute_points({"rec": 3, "new_stat_xyz": 10}, scoring)
    assert pts == 3.0
    assert "new_stat_xyz" in caplog.text


def test_custom_threshold_bonus():
    scoring = ScoringConfig(
        multipliers={"rush_yd": 0.1},
        custom_rules=[
            CustomScoringRule(
                name="100 rush",
                stat_key="rush_yd",
                threshold=100,
                bonus=3,
                comparison="gte",
            )
        ],
    )
    assert compute_points({"rush_yd": 100}, scoring) == 13.0
    assert compute_points({"rush_yd": 99}, scoring) == 9.9


def test_te_premium_adds_bonus_per_catch():
    ppr = ScoringConfig(multipliers=PPR_MULTIPLIERS)
    tep = ScoringConfig(multipliers={**PPR_MULTIPLIERS, "bonus_rec_te": 1.0})
    stats = {"rec": 6, "rec_yd": 70, "rec_td": 0.5}
    base = compute_points(stats, ppr, position="TE")
    premium = compute_points(stats, tep, position="TE")
    assert premium == pytest.approx(base + 6.0)
    wr = compute_points(stats, tep, position="WR")
    assert wr == pytest.approx(base)
