import pytest

from app.core.league_context import LeagueContext
from app.engines.base import Roster, RosterPlayerView
from app.engines.recommendation_ranker import (
    acceptance_probability,
    fairness_score,
    recommendation_label,
    trade_recommendation_score,
)
from app.engines.roster_intelligence import analyze_roster, marginal_values
from app.engines.trade_discovery import (
    _value_side_grade,
    compatibility_score,
    generate_candidates,
    generate_even_candidates,
)
from app.scoring.presets import PPR_MULTIPLIERS, make_bundle
from app.scoring.replacement_level import PlayerProjectionPoints, compute_replacement_levels
from app.services.ai_explain import template_explanation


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


def _player(pid: str, name: str, pos: str, slot: str, pts: float) -> RosterPlayerView:
    return RosterPlayerView(
        player_id=pid,
        full_name=name,
        position=pos,
        slot=slot,
        projected_points=pts,
        status="active",
    )


def _wr_heavy() -> Roster:
    return Roster(
        team_id="user",
        week=1,
        season=2025,
        players=[
            _player("qb1", "QB A", "QB", "QB", 18),
            _player("rb1", "RB A", "RB", "RB", 16),
            _player("rb2", "RB B", "RB", "RB", 12),
            _player("wr1", "WR A", "WR", "WR", 20),
            _player("wr2", "WR B", "WR", "WR", 17),
            _player("wr3", "WR C", "WR", "FLEX", 15),
            _player("wr4", "WR D", "WR", "BN", 14),
            _player("te1", "TE Weak", "TE", "TE", 5),
        ],
    )


def _te_heavy() -> Roster:
    return Roster(
        team_id="partner",
        week=1,
        season=2025,
        players=[
            _player("qb2", "QB B", "QB", "QB", 16),
            _player("rb3", "RB C", "RB", "RB", 14),
            _player("rb4", "RB D", "RB", "RB", 11),
            _player("wr5", "WR E", "WR", "WR", 10),
            _player("wr6", "WR F", "WR", "WR", 8),
            _player("te2", "TE Stud", "TE", "TE", 16),
            _player("te3", "TE Two", "TE", "BN", 12),
            _player("te4", "TE Three", "TE", "BN", 9),
        ],
    )


def _rb_heavy() -> Roster:
    return Roster(
        team_id="partner2",
        week=1,
        season=2025,
        players=[
            _player("qb3", "QB C", "QB", "QB", 15),
            _player("rb5", "RB E", "RB", "RB", 18),
            _player("rb6", "RB F", "RB", "RB", 15),
            _player("rb7", "RB G", "RB", "BN", 13),
            _player("wr7", "WR Thin", "WR", "WR", 7),
            _player("wr8", "WR Thinner", "WR", "WR", 6),
            _player("te5", "TE Ok", "TE", "TE", 8),
        ],
    )


def test_marginal_value_flags_surplus_wr():
    roster = _wr_heavy()
    ctx = _ctx()
    pool = [
        PlayerProjectionPoints(p.player_id, p.position, p.projected_points)
        for p in [*roster.players, *_te_heavy().players]
    ]
    # Pad replacement so TE5 / WR14 sit well below starters
    pool.extend(
        PlayerProjectionPoints(f"fa-wr-{i}", "WR", 8.0 - i * 0.2) for i in range(20)
    )
    pool.extend(PlayerProjectionPoints(f"fa-te-{i}", "TE", 6.0) for i in range(12))
    replacement = compute_replacement_levels(ctx, pool)
    rows = marginal_values(roster, replacement)
    wr4 = next(r for r in rows if r["player_id"] == "wr4")
    te = next(r for r in rows if r["player_id"] == "te1")
    assert wr4["projected_points"] > te["projected_points"]
    assert wr4["is_starter"] is False
    assert te["is_starter"] is True
    assert wr4["marginal_value"] > te["marginal_value"]


@pytest.mark.asyncio
async def test_compatibility_and_candidates_find_te_for_wr():
    ctx = _ctx()
    user = await analyze_roster(ctx, _wr_heavy(), team_name="User")
    partner = await analyze_roster(ctx, _te_heavy(), team_name="Partner")
    assert user.primary_need == "TE"
    assert user.primary_need is not None
    assert user.grades[user.primary_need] == user.grades["TE"]
    assert user.grades["TE"] in ("D", "F")
    assert user.grades.get("WR") not in ("D", "F")
    assert "WR" not in user.needs
    compat = compatibility_score(user, partner)
    assert compat["score"] > 0.3
    cands = generate_candidates(user, partner, compatibility=compat["score"])
    assert cands
    assert any(
        any(p.position == "TE" for p in c.receive) and any(p.position == "WR" for p in c.give)
        for c in cands
    )
    # no duplicate assets
    for c in cands:
        give_ids = {p.player_id for p in c.give}
        recv_ids = {p.player_id for p in c.receive}
        assert not (give_ids & recv_ids)

    even = generate_even_candidates(user, [user, partner], limit=4)
    assert 2 <= len(even) <= 4
    packages = {
        (tuple(sorted(p.player_id for p in cand.give)), tuple(sorted(p.player_id for p in cand.receive)))
        for cand, _ in even
    }
    assert len(packages) == len(even)
    for _, scored in even:
        assert scored["your_trade_grade"] in {"A", "B", "C"}
        assert scored["their_trade_grade"] in {"A", "B", "C"}
        assert scored["value_even"] >= 0.78
    assert any(scored["you_need_filled"] for _, scored in even)


@pytest.mark.asyncio
async def test_even_recs_spread_across_partners_and_shapes():
    ctx = _ctx()
    user = await analyze_roster(ctx, _wr_heavy(), team_name="User")
    te_club = await analyze_roster(ctx, _te_heavy(), team_name="TE Club")
    rb_club = await analyze_roster(ctx, _rb_heavy(), team_name="RB Club")
    even = generate_even_candidates(user, [user, te_club, rb_club], limit=4)
    assert len(even) == 4
    partners = [cand.partner_team_id for cand, _ in even]
    assert len(set(partners)) >= 2
    packages = {
        (
            cand.partner_team_id,
            tuple(sorted(p.player_id for p in cand.give)),
            tuple(sorted(p.player_id for p in cand.receive)),
        )
        for cand, _ in even
    }
    assert len(packages) == 4
    kinds = {cand.kind for cand, _ in even}
    assert len(kinds) >= 2


def test_even_side_grades_stay_fair_on_small_tilt():
    you = _value_side_grade(0.96, need_filled=True)
    them = _value_side_grade(1.04, need_filled=True)
    assert you in {"A", "B"}
    assert them in {"A", "B"}
    even_no_need = _value_side_grade(1.0, need_filled=False)
    assert even_no_need in {"A", "B"}
    smash_loser = _value_side_grade(0.62, need_filled=True)
    smash_winner = _value_side_grade(1.61, need_filled=False)
    assert smash_loser == "F"
    assert smash_winner == "A"


def test_trade_rank_formula_prefers_championship_lift():
    high = trade_recommendation_score(
        championship_delta=0.04,
        playoff_delta=0.07,
        weekly_delta=4.7,
        roster_fit=0.8,
        acceptance=0.74,
    )
    low = trade_recommendation_score(
        championship_delta=0.0,
        playoff_delta=0.0,
        weekly_delta=4.7,
        roster_fit=0.8,
        acceptance=0.74,
    )
    assert high > low
    assert recommendation_label(high) in {"recommended", "strongly_recommended", "consider"}


def test_fairness_and_acceptance_heuristics():
    even = fairness_score(10, 10.2)
    lopsided = fairness_score(10, 2)
    assert even > lopsided
    p = acceptance_probability(fairness=88, partner_weekly_delta=1.5, partner_need_filled=True)
    assert 0.4 <= p <= 0.95


def test_template_explanation_uses_only_payload_numbers():
    text = template_explanation(
        {
            "type": "trade",
            "trade": {"give": ["Player D"], "receive": ["Player G"]},
            "impact": {
                "weekly_points": 4.7,
                "playoff_probability": 0.07,
                "championship_probability": 0.04,
            },
            "roster": {"need": "TE", "surplus": "WR"},
            "partner": {"need": "WR", "surplus": "TE"},
            "acceptance_probability": 0.74,
        }
    )
    assert "Player D" in text
    assert "Player G" in text
    assert "4.7" in text
    assert "invent" not in text.lower()
