from app.engines.base import RosterPlayerView
from app.services.player_eligibility import player_is_claimable, sleeper_meta_is_current


def test_retired_qb_is_not_current():
    big_ben = {
        "full_name": "Ben Roethlisberger",
        "position": "QB",
        "team": "PIT",
        "status": "Active",
        "active": False,
        "birth_date": "1982-03-02",
        "search_rank": 40,
    }
    assert sleeper_meta_is_current(big_ben, 2026) is False


def test_retired_by_age_even_if_sleeper_says_active():
    big_ben = {
        "full_name": "Ben Roethlisberger",
        "position": "QB",
        "team": "PIT",
        "status": "Active",
        "active": True,
        "birth_date": "1982-03-02",
        "search_rank": 40,
    }
    assert sleeper_meta_is_current(big_ben, 2026) is False


def test_current_starter_is_eligible():
    allen = {
        "full_name": "Josh Allen",
        "position": "QB",
        "team": "BUF",
        "status": "Active",
        "active": True,
        "birth_date": "1996-05-21",
        "search_rank": 8,
    }
    assert sleeper_meta_is_current(allen, 2026) is True


def test_waiver_skips_retired_view():
    retired = RosterPlayerView(
        player_id="ben",
        full_name="Ben Roethlisberger",
        position="QB",
        slot="FA",
        status="active",
        projected_points=18.0,
        nfl_team="PIT",
        age=44,
        search_rank=40,
    )
    assert player_is_claimable(retired, 2026) is False
    current = RosterPlayerView(
        player_id="ja",
        full_name="Josh Allen",
        position="QB",
        slot="FA",
        status="active",
        projected_points=22.0,
        nfl_team="BUF",
        age=30,
        search_rank=8,
    )
    assert player_is_claimable(current, 2026) is True
