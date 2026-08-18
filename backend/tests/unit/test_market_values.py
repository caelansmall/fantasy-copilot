import pytest

from app.core.league_context import LeagueContext
from app.engines.base import Roster, RosterPlayerView
from app.engines.roster_intelligence import analyze_roster
from app.engines.trade_discovery import (
    TradeCandidate,
    describe_tilt,
    generate_even_candidates,
    score_even_trade,
)
from app.scoring.presets import PPR_MULTIPLIERS, make_bundle
from app.services.market_values import consensus_for_player, normalize_name, rank_to_score


def test_normalize_name_strips_suffixes():
    assert normalize_name("Amon-Ra St. Brown") == "amon ra st brown"
    assert normalize_name("Kenneth Walker III") == "kenneth walker"


def test_describe_tilt_direction_and_amount():
    even = describe_tilt(12.0, 12.1)
    assert even["side"] == "even"
    assert even["weekly_pts"] == 0.1
    toward_you = describe_tilt(10.0, 14.0)
    assert toward_you["side"] == "you"
    assert toward_you["weekly_pts"] == 4.0
    assert toward_you["pct"] > 10
    toward_them = describe_tilt(16.0, 11.0, give_mkt=80, recv_mkt=55)
    assert toward_them["side"] == "them"
    assert toward_them["weekly_pts"] == -5.0
    assert toward_them["market"] == -25.0


def test_consensus_blends_multiple_sources():
    player = RosterPlayerView(
        player_id="1",
        full_name="Ja'Marr Chase",
        position="WR",
        slot="WR",
        projected_points=18.0,
        search_rank=4,
    )
    market = {normalize_name("Ja'Marr Chase"): {"ffc_adp": 2.4, "espn_rank": 3}}
    row = consensus_for_player(player, market)
    assert row["source_count"] >= 3
    assert "sleeper_rank" in row["sources"]
    assert "ffc_adp" in row["sources"]
    assert "espn_rank" in row["sources"]
    assert "league_proj" in row["sources"]
    assert row["value"] > rank_to_score(40)


def test_streamer_qb_is_not_even_with_elite_rb():
    jones = RosterPlayerView(
        player_id="jones",
        full_name="Daniel Jones",
        position="QB",
        slot="QB",
        projected_points=19.2,
        search_rank=92,
    )
    bijan = RosterPlayerView(
        player_id="bijan",
        full_name="Bijan Robinson",
        position="RB",
        slot="RB",
        projected_points=18.4,
        search_rank=3,
    )
    jv = consensus_for_player(jones, {})
    bv = consensus_for_player(bijan, {})
    assert bv["value"] >= jv["value"] * 1.35
    assert bv["value"] - jv["value"] >= 20


@pytest.mark.asyncio
async def test_generate_even_respects_player_anchor():
    bundle = make_bundle(multipliers=PPR_MULTIPLIERS)
    ctx = LeagueContext(
        league_id="l1",
        config_version_id="c1",
        scoring=bundle.scoring,
        roster=bundle.roster,
        waivers=bundle.waivers,
        keeper_dynasty=bundle.keeper_dynasty,
        season=bundle.season,
    )

    def p(pid, name, pos, slot, pts):
        return RosterPlayerView(
            player_id=pid,
            full_name=name,
            position=pos,
            slot=slot,
            projected_points=pts,
            status="active",
        )

    user_roster = Roster(
        team_id="user",
        week=1,
        season=2025,
        players=[
            p("qb1", "QB A", "QB", "QB", 18),
            p("rb1", "RB A", "RB", "RB", 16),
            p("rb2", "RB B", "RB", "RB", 12),
            p("wr1", "WR A", "WR", "WR", 20),
            p("wr2", "WR B", "WR", "WR", 17),
            p("wr3", "WR C", "WR", "FLEX", 15),
            p("wr4", "WR D", "WR", "BN", 14),
            p("te1", "TE Weak", "TE", "TE", 5),
        ],
    )
    partner_roster = Roster(
        team_id="partner",
        week=1,
        season=2025,
        players=[
            p("qb2", "QB B", "QB", "QB", 16),
            p("rb3", "RB C", "RB", "RB", 14),
            p("rb4", "RB D", "RB", "RB", 11),
            p("wr5", "WR E", "WR", "WR", 10),
            p("wr6", "WR F", "WR", "WR", 8),
            p("te2", "TE Stud", "TE", "TE", 16),
            p("te3", "TE Two", "TE", "BN", 12),
            p("te4", "TE Three", "TE", "BN", 9),
        ],
    )

    user = await analyze_roster(ctx, user_roster, team_name="User")
    partner = await analyze_roster(ctx, partner_roster, team_name="Partner")
    even = generate_even_candidates(
        user, [user, partner], anchor_player_id="wr4", max_per_partner=10, limit=4
    )
    assert 2 <= len(even) <= 4
    for cand, _ in even:
        assert any(row.player_id == "wr4" for row in cand.give)
    team_only = generate_even_candidates(
        user, [user, partner], anchor_team_id="partner", max_per_partner=10, limit=4
    )
    assert 2 <= len(team_only) <= 4
    assert all(c.partner_team_id == "partner" for c, _ in team_only)
    packages = {
        (tuple(p.player_id for p in c.give), tuple(p.player_id for p in c.receive))
        for c, _ in team_only
    }
    assert len(packages) == len(team_only)


@pytest.mark.asyncio
async def test_jones_for_bijan_is_not_even():
    bundle = make_bundle(multipliers=PPR_MULTIPLIERS)
    ctx = LeagueContext(
        league_id="l1",
        config_version_id="c1",
        scoring=bundle.scoring,
        roster=bundle.roster,
        waivers=bundle.waivers,
        keeper_dynasty=bundle.keeper_dynasty,
        season=bundle.season,
    )

    def p(pid, name, pos, slot, pts, rank):
        return RosterPlayerView(
            player_id=pid,
            full_name=name,
            position=pos,
            slot=slot,
            projected_points=pts,
            search_rank=rank,
            status="active",
        )

    user_roster = Roster(
        team_id="user",
        week=1,
        season=2025,
        players=[
            p("jones", "Daniel Jones", "QB", "QB", 19.2, 92),
            p("rb1", "RB A", "RB", "RB", 11, 80),
            p("rb2", "RB B", "RB", "RB", 9, 110),
            p("wr1", "WR A", "WR", "WR", 14, 40),
            p("wr2", "WR B", "WR", "WR", 12, 55),
            p("te1", "TE A", "TE", "TE", 8, 70),
        ],
    )
    partner_roster = Roster(
        team_id="partner",
        week=1,
        season=2025,
        players=[
            p("qb2", "QB B", "QB", "QB", 17, 45),
            p("bijan", "Bijan Robinson", "RB", "RB", 18.4, 3),
            p("rb4", "RB D", "RB", "RB", 10, 90),
            p("wr5", "WR E", "WR", "WR", 11, 60),
            p("wr6", "WR F", "WR", "WR", 9, 95),
            p("te2", "TE B", "TE", "TE", 9, 50),
        ],
    )
    user = await analyze_roster(ctx, user_roster, team_name="User")
    partner = await analyze_roster(ctx, partner_roster, team_name="Partner")
    smash = TradeCandidate(
        partner_team_id="partner",
        partner_name="Partner",
        give=[p for p in user.players if p.player_id == "jones"],
        receive=[p for p in partner.players if p.player_id == "bijan"],
        compatibility=0.5,
        kind="1-for-1",
    )
    scored = score_even_trade(user, partner, smash)
    assert scored is not None
    assert scored["your_trade_grade"] == "A"
    assert scored["their_trade_grade"] == "F"
    assert scored["value_even"] < 0.78
    even = generate_even_candidates(user, [user, partner], limit=4)
    for cand, _ in even:
        ids = (
            {row.player_id for row in cand.give},
            {row.player_id for row in cand.receive},
        )
        assert ids != ({"jones"}, {"bijan"})
