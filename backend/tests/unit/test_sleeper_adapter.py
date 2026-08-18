import json
from pathlib import Path

import pytest

from app.adapters.sleeper import SLEEPER_SCORING_MAP, SleeperAdapter

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "sleeper"


@pytest.mark.asyncio
async def test_normalize_scoring_from_fixture():
    raw = json.loads((FIXTURES / "league.json").read_text(encoding="utf-8"))
    adapter = SleeperAdapter()
    scoring = await adapter.normalize_scoring(raw["scoring_settings"])
    assert scoring.multipliers["rec"] == 1.0
    assert scoring.multipliers["pass_td"] == 4.0
    assert any(r.name == "bonus_rec_yd_100" for r in scoring.custom_rules)
    await adapter.aclose()


@pytest.mark.asyncio
async def test_normalize_roster_config_from_fixture():
    raw = json.loads((FIXTURES / "league.json").read_text(encoding="utf-8"))
    adapter = SleeperAdapter()
    roster = await adapter.normalize_roster_config({"roster_positions": raw["roster_positions"]})
    assert roster.starting_slots["QB"] == 1
    assert roster.starting_slots["RB"] == 2
    assert roster.bench_size == 5
    assert roster.ir_spots == 1
    assert roster.resolved_total_roster_size == len(raw["roster_positions"])
    await adapter.aclose()


@pytest.mark.asyncio
async def test_normalize_super_flex_alias():
    adapter = SleeperAdapter()
    roster = await adapter.normalize_roster_config(
        {"roster_positions": ["QB", "RB", "WR", "TE", "SUPER_FLEX", "BN"]}
    )
    assert roster.starting_slots.get("SUPERFLEX") == 1
    assert "SUPER_FLEX" not in roster.starting_slots
    await adapter.aclose()


@pytest.mark.asyncio
async def test_fetch_rosters_empty_players():
    adapter = SleeperAdapter()

    class FakeResp:
        def raise_for_status(self):
            return None

        def json(self):
            return [{"roster_id": 1, "owner_id": "u1", "players": None, "starters": None}]

    async def fake_get(path):
        return FakeResp()

    adapter._client.get = fake_get  # type: ignore[method-assign]
    rosters = await adapter.fetch_rosters("123")
    assert rosters[0].player_ids == []
    await adapter.aclose()


def test_sleeper_scoring_map_covers_core_keys():
    for key in ("rec", "pass_td", "pass_yd", "rush_yd", "bonus_rec_te"):
        assert key in SLEEPER_SCORING_MAP
