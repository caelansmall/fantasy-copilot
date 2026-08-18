import pytest

from app.core.league_context import LeagueContext
from app.engines.base import Roster, RosterPlayerView
from app.engines.championship_simulator import ChampionshipSimulator, TeamSeasonView
from app.engines.draft_assistant import (
    DraftAssistant,
    detect_positional_run,
    detect_tier_breaks,
)
from app.scoring.presets import PPR_MULTIPLIERS, make_bundle


def _ctx() -> LeagueContext:
    bundle = make_bundle(multipliers=PPR_MULTIPLIERS)
    return LeagueContext(
        league_id="l1",
        config_version_id="c1",
        scoring=bundle.scoring,
        roster=bundle.roster,
        waivers=bundle.waivers,
        keeper_dynasty=bundle.keeper_dynasty,
        season=bundle.season,
    )


def test_positional_run_detection():
    run = detect_positional_run(["RB", "RB", "RB", "WR", "RB"], window=5)
    assert run is not None
    assert run["position"] == "RB"
    assert run["share"] >= 0.6


def test_tier_break_gap_detection():
    series = [("a", 20.0), ("b", 19.5), ("c", 19.0), ("d", 12.0), ("e", 11.5)]
    breaks = detect_tier_breaks(series, gap_factor=1.5)
    assert breaks
    assert breaks[0] == 3


@pytest.mark.asyncio
async def test_draft_assistant_best_available():
    ctx = _ctx()
    roster = Roster(
        team_id="t1",
        week=1,
        season=2025,
        players=[
            RosterPlayerView(
                player_id="1",
                full_name="QB1",
                position="QB",
                slot="QB",
                projected_points=20,
            )
        ],
    )
    available = [
        RosterPlayerView(
            player_id="2", full_name="RBStud", position="RB", slot="FA", projected_points=18
        ),
        RosterPlayerView(
            player_id="3", full_name="WRMeh", position="WR", slot="FA", projected_points=10
        ),
    ]
    result = await DraftAssistant().recommend(
        ctx,
        available=available,
        roster=roster,
        recent_pick_positions=["RB", "RB", "RB", "RB", "WR"],
    )
    assert result.data["best_available"]
    assert result.data["positional_run"]["position"] == "RB"


@pytest.mark.asyncio
async def test_championship_simulator_probabilities():
    ctx = _ctx()
    teams = [
        TeamSeasonView("t1", "User", 110, 15, ["t2", "t3", "t2", "t3"]),
        TeamSeasonView("t2", "Mid", 95, 15, ["t1", "t3", "t1", "t3"]),
        TeamSeasonView("t3", "Weak", 80, 15, ["t2", "t1", "t2", "t1"]),
        TeamSeasonView("t4", "Other", 90, 15, ["t3", "t2", "t3", "t1"]),
    ]
    # Fix schedules to be mutual-ish for 4 teams
    teams = [
        TeamSeasonView("t1", "User", 110, 12, ["t2", "t3", "t4", "t2"]),
        TeamSeasonView("t2", "Mid", 95, 12, ["t1", "t4", "t3", "t1"]),
        TeamSeasonView("t3", "Weak", 80, 12, ["t4", "t1", "t2", "t4"]),
        TeamSeasonView("t4", "Other", 90, 12, ["t3", "t2", "t1", "t3"]),
    ]
    result = await ChampionshipSimulator().simulate(
        ctx, teams=teams, user_team_id="t1", n=2000, seed=1
    )
    p = result.data["playoff_probability"]
    assert 0.5 <= p <= 1.0
    assert "seed_distribution" in result.data
    assert result.data["sensitivity"]["swing"] >= 0
