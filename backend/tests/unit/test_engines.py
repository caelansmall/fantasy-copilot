import pytest

from app.core.league_context import LeagueContext
from app.engines.base import ExternalContext, Roster, RosterPlayerView
from app.engines.lineup_optimizer import LineupOptimizer, lineup_is_valid
from app.engines.team_analyzer import TeamAnalyzer
from app.scoring.presets import PPR_MULTIPLIERS, make_bundle
from app.scoring.replacement_level import (
    PlayerProjectionPoints,
    compute_replacement_levels,
    compute_vor,
)


class NullStats:
    async def get_raw_stats(self, player_id: str, week: int, season: int):
        return {}


class NullProj:
    async def get_projection_points(self, ctx, player_id: str, week: int, season: int):
        return 0.0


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


def _roster() -> Roster:
    players = [
        RosterPlayerView(
            player_id="1",
            full_name="QB1",
            position="QB",
            slot="QB",
            status="active",
            bye_week=10,
            projected_points=22,
        ),
        RosterPlayerView(
            player_id="2",
            full_name="RB1",
            position="RB",
            slot="RB",
            status="active",
            bye_week=7,
            projected_points=18,
        ),
        RosterPlayerView(
            player_id="3",
            full_name="RB2",
            position="RB",
            slot="RB",
            status="active",
            bye_week=7,
            projected_points=14,
        ),
        RosterPlayerView(
            player_id="4",
            full_name="WR1",
            position="WR",
            slot="WR",
            status="active",
            bye_week=5,
            projected_points=16,
        ),
        RosterPlayerView(
            player_id="5",
            full_name="WR2",
            position="WR",
            slot="WR",
            status="active",
            bye_week=9,
            projected_points=13,
        ),
        RosterPlayerView(
            player_id="6",
            full_name="TE1",
            position="TE",
            slot="TE",
            status="questionable",
            bye_week=8,
            projected_points=10,
        ),
        RosterPlayerView(
            player_id="7",
            full_name="WR3",
            position="WR",
            slot="FLEX",
            status="active",
            bye_week=4,
            projected_points=12,
        ),
        RosterPlayerView(
            player_id="8",
            full_name="K1",
            position="K",
            slot="K",
            status="active",
            bye_week=6,
            projected_points=8,
        ),
        RosterPlayerView(
            player_id="9",
            full_name="DEF1",
            position="DEF",
            slot="DEF",
            status="active",
            bye_week=6,
            projected_points=7,
        ),
        RosterPlayerView(
            player_id="10",
            full_name="RB3",
            position="RB",
            slot="BN",
            status="active",
            bye_week=11,
            projected_points=9,
        ),
    ]
    return Roster(team_id="t1", week=1, season=2025, players=players)


@pytest.mark.asyncio
async def test_team_analyzer_grades_and_flags():
    result = await TeamAnalyzer().run(_ctx(), _roster(), NullStats(), NullProj(), ExternalContext())
    assert "grades" in result.data
    assert result.data["injury_flags"]
    assert any(c["bye_week"] == 7 for c in result.data["bye_collisions"])


@pytest.mark.asyncio
async def test_lineup_optimizer_valid_and_points():
    ctx = _ctx()
    roster = _roster()
    result = await LineupOptimizer().run(
        ctx, roster, NullStats(), NullProj(), ExternalContext(), mode="expected_value"
    )
    lineup_views = {
        slot: [
            RosterPlayerView(
                player_id=p["player_id"],
                full_name=p["name"],
                position=p["position"],
                slot=slot,
                projected_points=p["projected_points"],
            )
            for p in players
        ]
        for slot, players in result.data["lineup"].items()
    }
    assert lineup_is_valid(ctx, lineup_views)
    assert result.data["expected_points"] > 0
    assert "changes" in result.data
    assert result.data.get("week") == 1


@pytest.mark.asyncio
async def test_lineup_recommends_starting_benched_better_player():
    ctx = _ctx()
    roster = Roster(
        team_id="t1",
        week=3,
        season=2025,
        players=[
            RosterPlayerView(
                player_id="qb",
                full_name="QB",
                position="QB",
                slot="QB",
                projected_points=20,
                status="active",
            ),
            RosterPlayerView(
                player_id="rb1",
                full_name="RB start",
                position="RB",
                slot="RB",
                projected_points=16,
                status="active",
            ),
            RosterPlayerView(
                player_id="rb2",
                full_name="RB sit",
                position="RB",
                slot="RB",
                projected_points=6,
                status="active",
            ),
            RosterPlayerView(
                player_id="rb3",
                full_name="RB bench stud",
                position="RB",
                slot="BN",
                projected_points=15,
                status="active",
            ),
            RosterPlayerView(
                player_id="wr1",
                full_name="WR1",
                position="WR",
                slot="WR",
                projected_points=14,
                status="active",
            ),
            RosterPlayerView(
                player_id="wr2",
                full_name="WR2",
                position="WR",
                slot="WR",
                projected_points=12,
                status="active",
            ),
            RosterPlayerView(
                player_id="te",
                full_name="TE",
                position="TE",
                slot="TE",
                projected_points=9,
                status="active",
            ),
            RosterPlayerView(
                player_id="flex",
                full_name="Flex",
                position="WR",
                slot="FLEX",
                projected_points=11,
                status="active",
            ),
            RosterPlayerView(
                player_id="k",
                full_name="K",
                position="K",
                slot="K",
                projected_points=8,
                status="active",
            ),
            RosterPlayerView(
                player_id="def",
                full_name="DEF",
                position="DEF",
                slot="DEF",
                projected_points=7,
                status="active",
            ),
        ],
    )
    result = await LineupOptimizer().run(
        ctx, roster, NullStats(), NullProj(), ExternalContext()
    )
    names = {(c.get("start") or {}).get("name") for c in result.data["changes"]}
    assert "RB bench stud" in names
    assert result.data["changes"]


def test_replacement_level_and_vor():
    ctx = _ctx()
    pool = [PlayerProjectionPoints(str(i), "RB", float(20 - i)) for i in range(30)]
    levels = compute_replacement_levels(ctx, pool)
    assert "RB" in levels
    vor = compute_vor(20.0, "RB", levels)
    assert vor >= 0
