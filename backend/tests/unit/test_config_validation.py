import pytest
from pydantic import ValidationError

from app.schemas.league_config import (
    KeeperDynastyConfig,
    LeagueConfigBundle,
    RosterConfig,
    ScoringConfig,
    SeasonConfig,
    WaiverConfig,
)
from app.scoring.presets import PPR_MULTIPLIERS, make_bundle


def test_valid_bundle():
    bundle = make_bundle(multipliers=PPR_MULTIPLIERS)
    assert bundle.season.teams_in_league == 12


def test_starting_slots_exceed_roster_size():
    with pytest.raises(ValidationError):
        LeagueConfigBundle(
            scoring=ScoringConfig(multipliers={}),
            roster=RosterConfig(starting_slots={"QB": 5}, bench_size=0, total_roster_size=2),
            waivers=WaiverConfig(type="faab", faab_budget=100),
            keeper_dynasty=KeeperDynastyConfig(format="redraft"),
            season=SeasonConfig(teams_in_league=10, current_season=2025),
        )


def test_faab_requires_budget():
    with pytest.raises(ValidationError):
        LeagueConfigBundle(
            scoring=ScoringConfig(multipliers={}),
            roster=RosterConfig(starting_slots={"QB": 1}, bench_size=1, total_roster_size=2),
            waivers=WaiverConfig(type="faab", faab_budget=None),
            keeper_dynasty=KeeperDynastyConfig(format="redraft"),
            season=SeasonConfig(teams_in_league=10, current_season=2025),
        )


def test_dynasty_requires_rookie_rounds():
    with pytest.raises(ValidationError):
        LeagueConfigBundle(
            scoring=ScoringConfig(multipliers={}),
            roster=RosterConfig(starting_slots={"QB": 1}, bench_size=1, total_roster_size=2),
            waivers=WaiverConfig(type="rolling"),
            keeper_dynasty=KeeperDynastyConfig(
                format="dynasty", keeper_count=0, rookie_draft_rounds=None
            ),
            season=SeasonConfig(teams_in_league=10, current_season=2025),
        )


def test_playoff_teams_cannot_exceed_league_size():
    with pytest.raises(ValidationError):
        LeagueConfigBundle(
            scoring=ScoringConfig(multipliers={}),
            roster=RosterConfig(starting_slots={"QB": 1}, bench_size=1, total_roster_size=2),
            waivers=WaiverConfig(type="rolling"),
            keeper_dynasty=KeeperDynastyConfig(format="redraft"),
            season=SeasonConfig(
                teams_in_league=8,
                playoff_teams=10,
                current_season=2025,
            ),
        )
