import pytest

from app.engines.base import ExternalContext, Roster, RosterPlayerView
from app.engines.team_analyzer import TeamAnalyzer, position_unit_scores
from types import SimpleNamespace

from app.scoring.engine import compute_points
from app.scoring.presets import PPR_MULTIPLIERS, make_bundle
from app.services.decision_orchestrator import _trade_side_grade
from app.services.heuristic_projections import heuristic_raw_stats


def _ctx():
    bundle = make_bundle(multipliers=PPR_MULTIPLIERS)
    from app.core.league_context import LeagueContext

    return LeagueContext(
        league_id="l1",
        config_version_id="c1",
        scoring=bundle.scoring,
        roster=bundle.roster,
        waivers=bundle.waivers,
        keeper_dynasty=bundle.keeper_dynasty,
        season=bundle.season,
    )


def test_heuristic_stats_score_nonzero_for_skill_and_kicker():
    ctx = _ctx()
    for name, pos in (("Josh Allen", "QB"), ("Saquon Barkley", "RB"), ("Justin Tucker", "K")):
        player = SimpleNamespace(full_name=name, position=pos, status="active", search_rank=5)
        pts = compute_points(heuristic_raw_stats(player), ctx.scoring)
        assert pts > 0, f"{name} scored {pts}"


def test_heuristic_rank_separates_star_from_backup():
    ctx = _ctx()
    star = SimpleNamespace(full_name="Star RB", position="RB", status="active", search_rank=3)
    backup = SimpleNamespace(full_name="Backup RB", position="RB", status="active", search_rank=220)
    assert compute_points(heuristic_raw_stats(star), ctx.scoring) > compute_points(
        heuristic_raw_stats(backup), ctx.scoring
    ) + 4


@pytest.mark.asyncio
async def test_analyzer_does_not_give_everyone_an_a():
    ctx = _ctx()
    roster = Roster(
        team_id="t1",
        week=1,
        season=2026,
        players=[
            RosterPlayerView(
                player_id="1",
                full_name="Elite QB",
                position="QB",
                slot="QB",
                projected_points=24,
                status="active",
            ),
            RosterPlayerView(
                player_id="2",
                full_name="Replacement RB",
                position="RB",
                slot="RB",
                projected_points=4.5,
                status="active",
            ),
            RosterPlayerView(
                player_id="3",
                full_name="Replacement WR",
                position="WR",
                slot="WR",
                projected_points=3.2,
                status="active",
            ),
        ],
    )

    class Null:
        async def get_raw_stats(self, *args, **kwargs):
            return {}

        async def get_projection_points(self, *args, **kwargs):
            return 0.0

    result = await TeamAnalyzer().run(ctx, roster, Null(), Null(), ExternalContext())
    grades = {pos: g["grade"] for pos, g in result.data["grades"].items()}
    assert grades["QB"] in ("A", "B")
    assert grades["RB"] in ("D", "F")
    assert grades["WR"] in ("D", "F")
    assert len(set(grades.values())) > 1


def test_unit_score_uses_top_dedicated_starters_not_flex():
    ctx = _ctx()
    players = [
        RosterPlayerView(
            player_id="1", full_name="WR1", position="WR", slot="WR", projected_points=20
        ),
        RosterPlayerView(
            player_id="2", full_name="WR2", position="WR", slot="WR", projected_points=17
        ),
        RosterPlayerView(
            player_id="3", full_name="WR3", position="WR", slot="FLEX", projected_points=15
        ),
    ]
    scores = position_unit_scores(ctx, players)
    assert scores["WR"] == 37.0


def test_trade_side_grades_follow_impact():
    assert _trade_side_grade(4.0, need_filled=True) == "A"
    assert _trade_side_grade(-2.0, need_filled=False) == "F"
    assert _trade_side_grade(0.2, need_filled=False) == "C"
