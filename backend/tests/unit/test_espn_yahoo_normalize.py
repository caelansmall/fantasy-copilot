import pytest

from app.adapters.espn import EspnAdapter
from app.adapters.yahoo import YahooAdapter


@pytest.mark.asyncio
async def test_espn_normalize_scoring_and_roster():
    adapter = EspnAdapter(swid="{test}", espn_s2="cookie")
    scoring = await adapter.normalize_scoring(
        {
            "scoringItems": [
                {"statId": 53, "points": 1.0},
                {"statId": 4, "points": 4.0},
                {"statId": 25, "points": 6.0},
            ]
        }
    )
    assert scoring.multipliers["rec"] == 1.0
    assert scoring.multipliers["pass_td"] == 4.0
    roster = await adapter.normalize_roster_config(
        {"roster_positions": ["QB", "RB", "RB", "WR", "WR", "TE", "FLEX", "BN", "BN", "IR"]}
    )
    assert roster.starting_slots["RB"] == 2
    assert roster.bench_size == 2
    assert roster.ir_spots == 1
    await adapter.aclose()


@pytest.mark.asyncio
async def test_yahoo_normalize_scoring():
    adapter = YahooAdapter(access_token="x")
    scoring = await adapter.normalize_scoring(
        {"multipliers": {"rec": 0.5, "pass_td": 4.0, "rush_td": 6.0}}
    )
    assert scoring.multipliers["rec"] == 0.5
    roster = await adapter.normalize_roster_config({})
    assert roster.starting_slots["QB"] == 1
    await adapter.aclose()
