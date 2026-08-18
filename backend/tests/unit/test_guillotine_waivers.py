import pytest

from app.core.league_context import LeagueContext
from app.engines.base import Roster, RosterPlayerView
from app.engines.waiver_assistant import WaiverAssistant
from app.scoring.presets import HALF_PPR_MULTIPLIERS, make_bundle


def _ctx(fmt: str) -> LeagueContext:
    bundle = make_bundle(multipliers=HALF_PPR_MULTIPLIERS, format_name=fmt)
    return LeagueContext(
        league_id="l1",
        config_version_id="c1",
        scoring=bundle.scoring,
        roster=bundle.roster,
        waivers=bundle.waivers,
        keeper_dynasty=bundle.keeper_dynasty,
        season=bundle.season,
    )


def _roster() -> Roster:
    return Roster(
        team_id="t1",
        week=1,
        season=2025,
        players=[
            RosterPlayerView(
                player_id="own1",
                full_name="Hurt RB",
                position="RB",
                slot="RB",
                status="questionable",
                projected_points=12,
                floor_points=4,
                nfl_team="KC",
                age=26,
            )
        ],
    )


def _candidates() -> list[RosterPlayerView]:
    return [
        RosterPlayerView(
            player_id="boom",
            full_name="Boom WR",
            position="WR",
            slot="FA",
            projected_points=16,
            floor_points=3,
            ceiling_points=28,
            nfl_team="CHI",
            age=25,
        ),
        RosterPlayerView(
            player_id="floor",
            full_name="Floor RB",
            position="RB",
            slot="FA",
            projected_points=11,
            floor_points=9,
            ceiling_points=14,
            status="active",
            nfl_team="DEN",
            age=24,
        ),
    ]


@pytest.mark.asyncio
async def test_guillotine_prefers_floor_and_higher_faab_than_redraft():
    roster = _roster()
    cands = _candidates()
    redraft = await WaiverAssistant().recommend(_ctx("redraft"), roster, cands)
    guill = await WaiverAssistant().recommend(_ctx("guillotine"), roster, cands)

    assert guill.data["guillotine"] is True
    assert redraft.data.get("guillotine") is False

    # Same player pool: guillotine top bid should be more aggressive
    g_top = guill.data["recommendations"][0]
    r_by_id = {r["player_id"]: r for r in redraft.data["recommendations"]}
    assert g_top["faab_bid"] >= r_by_id[g_top["player_id"]]["faab_bid"]

    # Floor RB should rank ahead of boom WR under guillotine survival weighting
    g_rank = [r["player_id"] for r in guill.data["recommendations"]]
    assert g_rank.index("floor") < g_rank.index("boom")
