import pytest

from app.core.league_context import LeagueContext
from app.engines.base import Roster, RosterPlayerView
from app.engines.trade_analyzer import TradeAnalyzer
from app.engines.waiver_assistant import WaiverAssistant, faab_budget_fraction
from app.scoring.age_curves import draft_capital_value, get_age_curve_model
from app.scoring.presets import PPR_MULTIPLIERS, make_bundle


def _ctx(fmt: str = "redraft") -> LeagueContext:
    bundle = make_bundle(multipliers=PPR_MULTIPLIERS, format_name=fmt, superflex=fmt == "dynasty")
    return LeagueContext(
        league_id="l1",
        config_version_id="c1",
        scoring=bundle.scoring,
        roster=bundle.roster,
        waivers=bundle.waivers,
        keeper_dynasty=bundle.keeper_dynasty,
        season=bundle.season,
    )


def _p(pid, name, pos, pts, slot="BN", **kwargs):
    defaults = dict(
        player_id=pid,
        full_name=name,
        position=pos,
        slot=slot,
        status="active",
        projected_points=pts,
        nfl_team="KC",
        age=26,
    )
    defaults.update(kwargs)
    return RosterPlayerView(**defaults)


@pytest.mark.asyncio
async def test_trade_analyzer_prefers_positional_need():
    ctx = _ctx()
    roster = Roster(
        team_id="t1",
        week=1,
        season=2025,
        players=[
            _p("1", "RB1", "RB", 18, "RB"),
            _p("2", "RB2", "RB", 14, "RB"),
            _p("3", "WR1", "WR", 8, "WR"),  # weak WR
        ],
    )
    # Giving a strong RB for a strong WR should help WR-needy team
    result = await TradeAnalyzer().analyze(
        ctx,
        your_roster=roster,
        their_roster=None,
        give_players=[_p("2", "RB2", "RB", 14)],
        receive_players=[_p("9", "WRStud", "WR", 17)],
        your_grades={"RB": "A", "WR": "F"},
    )
    assert result.data["differential"] > 0
    assert result.data["verdict"] in ("accept", "neutral")
    assert "WR" in str(result.data["your_positional_grades"])


@pytest.mark.asyncio
async def test_dynasty_trade_uses_age_curve_when_flagged():
    ctx = _ctx("dynasty")
    roster = Roster(team_id="t1", week=1, season=2025, players=[])
    from datetime import date

    result = await TradeAnalyzer().analyze(
        ctx,
        your_roster=roster,
        their_roster=None,
        give_players=[_p("old", "Old RB", "RB", 16)],
        receive_players=[_p("young", "Young RB", "RB", 14)],
        your_grades={"RB": "C"},
        birthdates={
            "old": date(1994, 1, 1),
            "young": date(2003, 1, 1),
        },
        enable_dynasty=True,
        give_picks=[],
        receive_picks=[1],
    )
    assert result.data["mode"] == "dynasty"
    assert result.data["your_receive_value"] > result.data["your_give_value"]


def test_faab_curve_top_percentile():
    assert 0.35 <= faab_budget_fraction(0.995) <= 0.45
    assert faab_budget_fraction(0.5) < faab_budget_fraction(0.95)


@pytest.mark.asyncio
async def test_waiver_assistant_ranks_and_bids():
    ctx = _ctx()
    roster = Roster(
        team_id="t1",
        week=1,
        season=2025,
        players=[_p("1", "RB1", "RB", 12, "RB")],
    )
    candidates = [
        _p("a", "FA1", "RB", 11, "FA"),
        _p("b", "FA2", "WR", 9, "FA"),
        _p("c", "FA3", "RB", 3, "FA"),
    ]
    result = await WaiverAssistant().recommend(
        ctx, roster, candidates, remaining_faab=100, weeks_remaining=10
    )
    recs = result.data["recommendations"]
    assert recs
    assert recs[0]["faab_bid"] >= recs[-1]["faab_bid"]
    assert result.data.get("suggested_moves")
    assert result.data["suggested_moves"][0]["reason"]
    assert "FAAB" in result.summary or "waiver" in result.summary.lower() or recs[0]["name"]


@pytest.mark.asyncio
async def test_waiver_ignores_retired_quarterback():
    ctx = _ctx()
    roster = Roster(
        team_id="t1",
        week=1,
        season=2026,
        players=[_p("1", "RB1", "RB", 12, "RB")],
    )
    result = await WaiverAssistant().recommend(
        ctx,
        roster,
        [
            _p(
                "ben",
                "Ben Roethlisberger",
                "QB",
                18,
                "FA",
                age=44,
                nfl_team="PIT",
            ),
            _p("fa", "Available WR", "WR", 9, "FA", age=25, nfl_team="CHI"),
        ],
        remaining_faab=100,
        weeks_remaining=10,
    )
    names = [r["name"] for r in result.data["recommendations"]]
    assert "Ben Roethlisberger" not in names
    assert "Available WR" in names


def test_age_curve_rb_decays_faster_than_qb():
    model = get_age_curve_model()
    assert model.age_decay("RB", 29) < model.age_decay("QB", 29)
    assert draft_capital_value(1) > draft_capital_value(3)
