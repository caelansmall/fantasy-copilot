import pytest

from app.core.league_context import LeagueContext
from app.engines.base import ExternalContext, Roster, RosterPlayerView
from app.engines.team_analyzer import TeamAnalyzer
from app.scoring.positional_value import player_asset_score, player_letter_grade
from app.scoring.presets import PPR_MULTIPLIERS, make_bundle
from app.services.heuristic_projections import heuristic_raw_stats
from app.scoring.engine import compute_points
from types import SimpleNamespace


def _ctx(fmt: str = "redraft") -> LeagueContext:
    bundle = make_bundle(multipliers=PPR_MULTIPLIERS, format_name=fmt)
    return LeagueContext(
        league_id="l1",
        config_version_id="c1",
        scoring=bundle.scoring,
        roster=bundle.roster,
        waivers=bundle.waivers,
        keeper_dynasty=bundle.keeper_dynasty,
        season=bundle.season,
    )


def _p(**kwargs) -> RosterPlayerView:
    defaults = dict(
        player_id="1",
        full_name="Player",
        position="QB",
        slot="QB",
        projected_points=16,
        status="active",
    )
    defaults.update(kwargs)
    return RosterPlayerView(**defaults)


class Null:
    async def get_raw_stats(self, *args, **kwargs):
        return {}

    async def get_projection_points(self, *args, **kwargs):
        return 0.0


@pytest.mark.asyncio
async def test_ravens_def_is_not_an_f():
    ctx = _ctx("redraft")
    roster = Roster(
        team_id="t1",
        week=1,
        season=2026,
        players=[
            _p(
                player_id="def",
                full_name="Baltimore Ravens",
                position="DEF",
                slot="DEF",
                projected_points=9.2,
                nfl_team="BAL",
                search_rank=400,
            )
        ],
    )
    result = await TeamAnalyzer().run(ctx, roster, Null(), Null(), ExternalContext())
    assert result.data["grades"]["DEF"]["grade"] in ("A", "B", "C")


@pytest.mark.asyncio
async def test_startable_qb_is_not_a_d():
    ctx = _ctx("dynasty")
    roster = Roster(
        team_id="t1",
        week=1,
        season=2026,
        players=[
            _p(
                full_name="Solid QB",
                projected_points=16.4,
                search_rank=48,
                age=25,
            )
        ],
    )
    result = await TeamAnalyzer().run(ctx, roster, Null(), Null(), ExternalContext())
    assert result.data["grades"]["QB"]["grade"] in ("A", "B", "C")
    assert result.data["grade_mode"] == "dynasty"


def test_elite_wr_and_te_are_a():
    ctx_d = _ctx("dynasty")
    ctx_r = _ctx("redraft")
    amon_ra = _p(
        player_id="arsb",
        full_name="Amon-Ra St. Brown",
        position="WR",
        slot="WR",
        projected_points=16.8,
        search_rank=14,
        age=25,
    )
    bowers = _p(
        player_id="bb",
        full_name="Brock Bowers",
        position="TE",
        slot="TE",
        projected_points=13.4,
        search_rank=28,
        age=22,
    )
    assert player_letter_grade(ctx_d, amon_ra) == "A"
    assert player_letter_grade(ctx_r, amon_ra) == "A"
    assert player_letter_grade(ctx_d, bowers) == "A"
    assert player_letter_grade(ctx_r, bowers) == "A"


def test_rookie_rb_upside_is_not_a_d():
    ctx = _ctx("dynasty")
    price = _p(
        player_id="jp",
        full_name="Jadarian Price",
        position="RB",
        slot="BN",
        projected_points=6.4,
        search_rank=96,
        age=21,
        draft_year=2025,
    )
    grade = player_letter_grade(ctx, price)
    assert grade in ("A", "B", "C")
    assert player_asset_score(ctx, price) >= 60


def test_dynasty_prefers_young_qb_over_aging_volume():
    ctx_d = _ctx("dynasty")
    ctx_r = _ctx("redraft")
    young = _p(player_id="y", projected_points=15.0, search_rank=35, age=24)
    old = _p(player_id="o", projected_points=18.5, search_rank=20, age=37)
    assert player_asset_score(ctx_d, young) > player_asset_score(ctx_d, old)
    assert player_asset_score(ctx_r, old) > player_asset_score(ctx_r, young)


@pytest.mark.asyncio
async def test_super_flex_slot_is_not_graded():
    ctx = _ctx("dynasty")
    ctx.roster.starting_slots["SUPER_FLEX"] = 1
    roster = Roster(
        team_id="t1",
        week=1,
        season=2026,
        players=[
            _p(
                player_id="qb1",
                full_name="Starter QB",
                position="QB",
                slot="QB",
                projected_points=18.0,
                search_rank=20,
                age=26,
            ),
            _p(
                player_id="qb2",
                full_name="QB Two",
                position="QB",
                slot="BN",
                projected_points=14.0,
                search_rank=55,
                age=25,
            ),
        ],
    )
    result = await TeamAnalyzer().run(ctx, roster, Null(), Null(), ExternalContext())
    grades = result.data["grades"]
    assert "SUPER_FLEX" not in grades
    assert "SUPERFLEX" not in grades
    assert "QB" in grades
    assert grades["QB"]["grade"] in ("A", "B", "C")


def test_def_heuristic_not_crushed_by_bad_search_rank():
    ctx = _ctx()
    ravens = SimpleNamespace(
        full_name="Baltimore Ravens", position="DEF", status="active", search_rank=450
    )
    pts = compute_points(heuristic_raw_stats(ravens), ctx.scoring)
    assert pts >= 7.0


def test_te_premium_league_grades_tes_higher():
    from app.scoring.engine import league_typical_weekly
    from app.services.market_values import consensus_for_player

    stats = {"rec": 6.0, "rec_yd": 72.0, "rec_td": 0.45}
    ppr_bundle = make_bundle(multipliers=PPR_MULTIPLIERS)
    tep_bundle = make_bundle(multipliers={**PPR_MULTIPLIERS, "bonus_rec_te": 1.0})
    ctx_ppr = LeagueContext(
        league_id="l1",
        config_version_id="c1",
        scoring=ppr_bundle.scoring,
        roster=ppr_bundle.roster,
        waivers=ppr_bundle.waivers,
        keeper_dynasty=ppr_bundle.keeper_dynasty,
        season=ppr_bundle.season,
    )
    ctx_tep = LeagueContext(
        league_id="l1",
        config_version_id="c1",
        scoring=tep_bundle.scoring,
        roster=tep_bundle.roster,
        waivers=tep_bundle.waivers,
        keeper_dynasty=tep_bundle.keeper_dynasty,
        season=tep_bundle.season,
    )
    assert league_typical_weekly(ctx_tep, "TE") > league_typical_weekly(ctx_ppr, "TE")
    te_ppr = _p(
        player_id="te1",
        full_name="Bowers",
        position="TE",
        slot="TE",
        projected_points=compute_points(stats, ctx_ppr.scoring, position="TE"),
        search_rank=12,
    )
    te_tep = _p(
        player_id="te1",
        full_name="Bowers",
        position="TE",
        slot="TE",
        projected_points=compute_points(stats, ctx_tep.scoring, position="TE"),
        search_rank=12,
    )
    assert te_tep.projected_points > te_ppr.projected_points
    assert player_asset_score(ctx_tep, te_tep) > player_asset_score(ctx_ppr, te_ppr)
    assert consensus_for_player(te_tep, {}, ctx_tep)["value"] > consensus_for_player(
        te_ppr, {}, ctx_ppr
    )["value"]
