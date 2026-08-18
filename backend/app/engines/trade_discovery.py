"""League-wide trade compatibility and candidate generation."""

from __future__ import annotations

from dataclasses import dataclass
from itertools import combinations

from app.engines.base import Roster, RosterPlayerView
from app.engines.roster_intelligence import RosterIntel
from app.services.market_values import consensus_for_player, positional_vor

BENCH_SLOTS = {"BN", "BENCH", "IR", "TAXI", "RESERVE"}


@dataclass
class TradeCandidate:
    partner_team_id: str
    partner_name: str
    give: list[RosterPlayerView]
    receive: list[RosterPlayerView]
    compatibility: float
    kind: str  # 1-for-1, 2-for-1, 1-for-2, 2-for-2

    def player_ids(self) -> tuple[tuple[str, ...], tuple[str, ...]]:
        return (
            tuple(sorted(p.player_id for p in self.give)),
            tuple(sorted(p.player_id for p in self.receive)),
        )


def compatibility_score(user: RosterIntel, partner: RosterIntel) -> dict:
    """MVP weights: 30% complementary needs, 25% surplus, 20% value, 10% construction.

    Manager behavior / trade history omitted (0%). Remaining 15% reserved.
    """
    need_align = 0.0
    if user.primary_need and user.primary_need in partner.surplus:
        need_align += 0.6
    if partner.primary_need and partner.primary_need in user.surplus:
        need_align += 0.4
    extra = len(set(user.needs) & set(partner.surplus)) + len(
        set(partner.needs) & set(user.surplus)
    )
    need_align = min(1.0, need_align + 0.1 * extra)

    surplus_align = 0.0
    if user.primary_surplus and partner.primary_need == user.primary_surplus:
        surplus_align += 0.5
    if partner.primary_surplus and user.primary_need == partner.primary_surplus:
        surplus_align += 0.5

    value_gap = abs(user.starting_value - partner.starting_value)
    value_score = max(0.0, 1.0 - value_gap / 40.0)

    construction = 0.5
    if user.fragile:
        construction -= 0.1
    if partner.fragile:
        construction += 0.1
    construction = min(1.0, max(0.0, construction))

    score = (
        0.30 * need_align
        + 0.25 * surplus_align
        + 0.20 * value_score
        + 0.10 * construction
        + 0.15 * 0.5
    )
    return {
        "team_id": partner.team_id,
        "team_name": partner.team_name,
        "score": round(score, 3),
        "need_align": round(need_align, 3),
        "surplus_align": round(surplus_align, 3),
        "value_score": round(value_score, 3),
        "user_need": user.primary_need,
        "user_surplus": user.primary_surplus,
        "partner_need": partner.primary_need,
        "partner_surplus": partner.primary_surplus,
    }


def _tradable(players: list[RosterPlayerView], positions: list[str] | None = None) -> list[RosterPlayerView]:
    out = []
    for p in players:
        if p.position in ("K", "DEF"):
            continue
        if positions and p.position not in positions:
            continue
        out.append(p)
    return sorted(out, key=lambda x: x.projected_points, reverse=True)


def _package_evenness(
    give: list[RosterPlayerView],
    recv: list[RosterPlayerView],
    ctx=None,
) -> float:
    give_pts = sum(max(1.0, positional_vor(p, ctx) + 10.0) for p in give)
    recv_pts = sum(max(1.0, positional_vor(p, ctx) + 10.0) for p in recv)
    denom = max(give_pts, recv_pts, 1.0)
    return 1.0 - min(1.0, abs(give_pts - recv_pts) / denom)


def generate_candidates(
    user: RosterIntel,
    partner: RosterIntel,
    *,
    compatibility: float,
    max_per_partner: int = 12,
    require_give_id: str | None = None,
    require_recv_id: str | None = None,
    prefer_even: bool = False,
    ctx=None,
) -> list[TradeCandidate]:
    """Generate 1-for-1, 2-for-1, 1-for-2, 2-for-2 packages that swap surplus for need."""
    anchored = bool(require_give_id or require_recv_id)
    wide = anchored or prefer_even
    user_give_pos = user.surplus or [p.position for p in user.players]
    partner_give_pos = partner.surplus or [p.position for p in partner.players]
    if user.primary_need:
        partner_give_pos = list({user.primary_need, *partner_give_pos})
    if partner.primary_need:
        user_give_pos = list({partner.primary_need, *user_give_pos})

    user_pool = _tradable(user.players, None if wide else user_give_pos)
    partner_pool = _tradable(partner.players, None if wide else partner_give_pos)
    if not user_pool or not partner_pool:
        user_pool = _tradable(user.players)
        partner_pool = _tradable(partner.players)

    pool_n = 12 if wide else 8
    # Prefer sending bench/surplus pieces
    user_send = sorted(
        user_pool,
        key=lambda p: (
            0 if p.slot.upper() in BENCH_SLOTS else 1,
            -p.projected_points if p.position in (user.surplus or []) else p.projected_points,
        ),
    )[:pool_n]
    partner_send = sorted(
        partner_pool,
        key=lambda p: (
            0 if require_recv_id and p.player_id == require_recv_id else 1,
            0 if (user.primary_need and p.position == user.primary_need) else 1,
            -p.projected_points,
        ),
    )[:pool_n]
    if require_give_id:
        pinned = [p for p in user.players if p.player_id == require_give_id]
        user_send = pinned + [p for p in user_send if p.player_id != require_give_id]
    if require_recv_id:
        pinned = [p for p in partner.players if p.player_id == require_recv_id]
        partner_send = pinned + [p for p in partner_send if p.player_id != require_recv_id]

    cands: list[TradeCandidate] = []
    seen: set[tuple] = set()

    def add(give: list[RosterPlayerView], recv: list[RosterPlayerView], kind: str) -> None:
        if not give or not recv:
            return
        ids = (
            tuple(sorted(p.player_id for p in give)),
            tuple(sorted(p.player_id for p in recv)),
        )
        if ids in seen:
            return
        if set(ids[0]) & set(ids[1]):
            return
        seen.add(ids)
        cands.append(
            TradeCandidate(
                partner_team_id=partner.team_id,
                partner_name=partner.team_name,
                give=give,
                receive=recv,
                compatibility=compatibility,
                kind=kind,
            )
        )

    one_n = len(user_send) if prefer_even else 6
    for g in user_send[:one_n]:
        for r in partner_send[:one_n]:
            if (
                not prefer_even
                and g.position == r.position
                and abs(g.projected_points - r.projected_points) < 0.8
            ):
                continue
            add([g], [r], "1-for-1")

    for g1, g2 in combinations(user_send[: 6 if prefer_even else 5], 2):
        for r in partner_send[: 6 if prefer_even else 4]:
            if not prefer_even and r.projected_points < max(g1.projected_points, g2.projected_points) - 2:
                continue
            add([g1, g2], [r], "2-for-1")

    for g in user_send[: 6 if prefer_even else 4]:
        for r1, r2 in combinations(partner_send[: 6 if prefer_even else 5], 2):
            if not prefer_even and g.projected_points < max(r1.projected_points, r2.projected_points) - 2:
                continue
            add([g], [r1, r2], "1-for-2")

    for g1, g2 in combinations(user_send[: 5 if prefer_even else 4], 2):
        for r1, r2 in combinations(partner_send[: 5 if prefer_even else 4], 2):
            add([g1, g2], [r1, r2], "2-for-2")

    if require_give_id:
        cands = [c for c in cands if any(p.player_id == require_give_id for p in c.give)]
    if require_recv_id:
        cands = [c for c in cands if any(p.player_id == require_recv_id for p in c.receive)]

    if prefer_even:
        return _mix_kinds(cands, user, max_per_partner, ctx=ctx)

    def rank(c: TradeCandidate) -> float:
        recv_need = sum(1 for p in c.receive if p.position in (user.needs or []))
        give_surplus = sum(1 for p in c.give if p.position in (user.surplus or []))
        return recv_need * 2 + give_surplus + c.compatibility

    cands.sort(key=rank, reverse=True)
    return cands[:max_per_partner]


def _player_ids(cand: TradeCandidate) -> set[str]:
    return {p.player_id for p in cand.give} | {p.player_id for p in cand.receive}


def _pointless_lateral(user: RosterIntel, cand: TradeCandidate) -> bool:
    """Same-position swaps that don't upgrade a need — noise, not a rec."""
    give_pos = {p.position for p in cand.give}
    recv_pos = {p.position for p in cand.receive}
    if give_pos != recv_pos or len(give_pos) != 1:
        return False
    pos = next(iter(give_pos))
    give_pts = sum(p.projected_points for p in cand.give)
    recv_pts = sum(p.projected_points for p in cand.receive)
    upgrade_at_need = pos in (user.needs or []) and recv_pts > give_pts + 1.0
    if upgrade_at_need:
        return False
    return abs(give_pts - recv_pts) < 1.5


def _sends_primary_hole(team: RosterIntel, outgoing: list[RosterPlayerView], incoming: list[RosterPlayerView]) -> bool:
    if not team.primary_need:
        return False
    giving = [p for p in outgoing if p.position == team.primary_need]
    getting = [p for p in incoming if p.position == team.primary_need]
    if not giving:
        return False
    if not getting:
        return True
    return max(p.projected_points for p in getting) <= max(p.projected_points for p in giving) + 0.4


def _mix_kinds(
    cands: list[TradeCandidate], user: RosterIntel, limit: int, ctx=None
) -> list[TradeCandidate]:
    """Keep a mix of 1-for-1 / 2-for-1 / 1-for-2 / 2-for-2 instead of 16 near-even laterals."""
    cleaned = [c for c in cands if not _pointless_lateral(user, c)]
    if len(cleaned) < max(4, limit // 2):
        cleaned = cands
    buckets: dict[str, list[TradeCandidate]] = {
        "1-for-1": [],
        "2-for-1": [],
        "1-for-2": [],
        "2-for-2": [],
    }
    for c in cleaned:
        buckets.setdefault(c.kind, []).append(c)

    def kind_rank(c: TradeCandidate) -> float:
        recv_need = sum(1 for p in c.receive if p.position in (user.needs or []))
        give_surplus = sum(1 for p in c.give if p.position in (user.surplus or []))
        swap = 1.0 if {p.position for p in c.give} != {p.position for p in c.receive} else 0.2
        return recv_need * 2 + give_surplus + swap + _package_evenness(c.give, c.receive, ctx)

    for rows in buckets.values():
        rows.sort(key=kind_rank, reverse=True)

    mixed: list[TradeCandidate] = []
    seen: set[tuple] = set()
    kinds = ["1-for-1", "2-for-1", "1-for-2", "2-for-2"]
    slot = 0
    while len(mixed) < limit:
        progressed = False
        for kind in kinds:
            bucket = buckets.get(kind) or []
            if slot >= len(bucket):
                continue
            cand = bucket[slot]
            ids = cand.player_ids()
            if ids in seen:
                continue
            seen.add(ids)
            mixed.append(cand)
            progressed = True
            if len(mixed) >= limit:
                break
        if not progressed:
            break
        slot += 1
    return mixed


def _deal_interest(
    user: RosterIntel,
    cand: TradeCandidate,
    scored: dict,
) -> float:
    give_pos = {p.position for p in cand.give}
    recv_pos = {p.position for p in cand.receive}
    pos_swap = 1.0 if give_pos != recv_pos else 0.2
    kind = {"1-for-1": 0.55, "2-for-1": 0.9, "1-for-2": 0.9, "2-for-2": 0.7}.get(cand.kind, 0.5)
    return (
        0.50 * float(scored["value_even"])
        + 0.18 * (1.0 if scored["you_need_filled"] else 0.0)
        + 0.10 * (1.0 if scored["they_need_filled"] else 0.0)
        + 0.12 * pos_swap
        + 0.06 * cand.compatibility
        + 0.04 * kind
    )


def diversify_trades(
    ranked: list[tuple[TradeCandidate, dict]],
    *,
    limit: int,
    max_per_partner: int,
    reserved_ids: set[str] | None = None,
) -> list[tuple[TradeCandidate, dict]]:
    """Spread recs across partners, players, and package shapes."""
    remaining = list(ranked)
    picked: list[tuple[TradeCandidate, dict]] = []
    reserved = reserved_ids or set()

    def partner_count(team_id: str) -> int:
        return sum(1 for c, _ in picked if c.partner_team_id == team_id)

    def used_players() -> set[str]:
        used: set[str] = set()
        for c, _ in picked:
            used |= _player_ids(c)
        return used

    def used_kinds() -> set[str]:
        return {c.kind for c, _ in picked}

    def take(*, max_partner: int, max_shared: int, prefer_new_kind: bool) -> bool:
        used = used_players() - reserved
        kinds = used_kinds()
        for i, item in enumerate(remaining):
            cand = item[0]
            if partner_count(cand.partner_team_id) >= max_partner:
                continue
            ids = _player_ids(cand) - reserved
            if len(ids & used) > max_shared:
                continue
            if prefer_new_kind and kinds and cand.kind in kinds:
                continue
            picked.append(remaining.pop(i))
            return True
        return False

    while remaining and len(picked) < limit:
        if take(max_partner=max_per_partner, max_shared=0, prefer_new_kind=True):
            continue
        if take(max_partner=max_per_partner, max_shared=0, prefer_new_kind=False):
            continue
        if take(max_partner=max_per_partner, max_shared=1, prefer_new_kind=False):
            continue
        if take(max_partner=max(max_per_partner, 2), max_shared=2, prefer_new_kind=False):
            continue
        picked.append(remaining.pop(0))
    return picked


def describe_tilt(
    give_pts: float,
    recv_pts: float,
    give_mkt: float | None = None,
    recv_mkt: float | None = None,
    *,
    even_band: float = 0.03,
) -> dict:
    """Positive lean / weekly_pts means the deal favors you."""
    weekly = recv_pts - give_pts
    weekly_denom = max(abs(give_pts), abs(recv_pts), 1.0)
    weekly_lean = weekly / weekly_denom
    market_delta = None
    market_lean = None
    if give_mkt is not None and recv_mkt is not None:
        market_delta = recv_mkt - give_mkt
        market_denom = max(abs(give_mkt), abs(recv_mkt), 1.0)
        market_lean = market_delta / market_denom
        lean = 0.15 * weekly_lean + 0.85 * market_lean
    else:
        lean = weekly_lean
    lean = max(-1.0, min(1.0, lean))
    if abs(lean) < even_band:
        side = "even"
    elif lean > 0:
        side = "you"
    else:
        side = "them"
    return {
        "side": side,
        "lean": round(lean, 3),
        "pct": round(abs(lean) * 100, 1),
        "weekly_pts": round(weekly, 2),
        "market": round(market_delta, 1) if market_delta is not None else None,
        "give_pts": round(give_pts, 1),
        "recv_pts": round(recv_pts, 1),
        "give_market": round(give_mkt, 1) if give_mkt is not None else None,
        "recv_market": round(recv_mkt, 1) if recv_mkt is not None else None,
    }


def _value_side_grade(ratio: float, *, need_filled: bool) -> str:
    """Grade from value received / value given. 1.0 is even.

    A QB streaming week matching an RB1's raw points is still a smash — ratio
    catches that. Need-fit cannot rescue a 0.65 value ratio.
    """
    if ratio < 0.70:
        return "F"
    if ratio < 0.80:
        return "D"
    if ratio < 0.90:
        return "C"
    if ratio < 1.12:
        return "A" if need_filled else "B"
    return "A"


def _player_trade_value(
    player: RosterPlayerView,
    market_values: dict[str, dict] | None,
    ctx=None,
) -> float:
    row = (market_values or {}).get(player.player_id)
    if row and row.get("value") is not None:
        return float(row["value"])
    return float(consensus_for_player(player, {}, ctx)["value"])


def _best_rank(player: RosterPlayerView, market_values: dict[str, dict] | None) -> int | None:
    row = (market_values or {}).get(player.player_id) or {}
    rank = row.get("best_rank")
    if rank is not None:
        try:
            return int(rank)
        except (TypeError, ValueError):
            pass
    return player.search_rank


def _elite_mismatch(
    give: list[RosterPlayerView],
    recv: list[RosterPlayerView],
    market_values: dict[str, dict] | None,
) -> bool:
    """1-for-1 of a top-12 overall for a player outside the top 40 is never even."""
    if len(give) != 1 or len(recv) != 1:
        return False
    g = _best_rank(give[0], market_values)
    r = _best_rank(recv[0], market_values)
    if g is None or r is None:
        return False
    lo, hi = min(g, r), max(g, r)
    if lo <= 12 and hi >= 40:
        return True
    return hi - lo >= 55


def score_even_trade(
    user: RosterIntel,
    partner: RosterIntel,
    cand: TradeCandidate,
    *,
    market_values: dict[str, dict] | None = None,
    min_even: float | None = None,
    ctx=None,
) -> dict | None:
    """Score a deal on trade value (VOR + ranks), not raw weekly points."""
    give_pts = sum(p.projected_points for p in cand.give)
    recv_pts = sum(p.projected_points for p in cand.receive)
    give_mkt = sum(_player_trade_value(p, market_values, ctx) for p in cand.give)
    recv_mkt = sum(_player_trade_value(p, market_values, ctx) for p in cand.receive)
    mkt_denom = max(give_mkt, recv_mkt, 1.0)
    market_even = 1.0 - min(1.0, abs(give_mkt - recv_mkt) / mkt_denom)
    give_vor = sum(positional_vor(p, ctx) for p in cand.give)
    recv_vor = sum(positional_vor(p, ctx) for p in cand.receive)
    vor_denom = max(abs(give_vor), abs(recv_vor), 1.0)
    vor_even = 1.0 - min(1.0, abs(give_vor - recv_vor) / vor_denom)
    value_even = 0.80 * market_even + 0.20 * vor_even
    if min_even is not None and value_even < min_even:
        return None

    you_need = bool(user.primary_need) and any(p.position == user.primary_need for p in cand.receive)
    they_need = bool(partner.primary_need) and any(
        p.position == partner.primary_need for p in cand.give
    )
    you_surplus = bool(user.primary_surplus) and any(
        p.position == user.primary_surplus for p in cand.give
    )
    they_surplus = bool(partner.primary_surplus) and any(
        p.position == partner.primary_surplus for p in cand.receive
    )

    you_ratio = recv_mkt / max(give_mkt, 1.0)
    they_ratio = give_mkt / max(recv_mkt, 1.0)
    you_delta = recv_pts - give_pts
    they_delta = give_pts - recv_pts
    your_grade = _value_side_grade(you_ratio, need_filled=you_need)
    their_grade = _value_side_grade(they_ratio, need_filled=they_need)
    tilt = describe_tilt(give_pts, recv_pts, give_mkt, recv_mkt)

    mutual_need = (0.5 if you_need else 0.0) + (0.5 if they_need else 0.0)
    mutual_surplus = (0.5 if you_surplus else 0.0) + (0.5 if they_surplus else 0.0)
    even_score = 0.70 * value_even + 0.20 * mutual_need + 0.10 * mutual_surplus

    you_names = ", ".join(p.full_name for p in cand.receive) or "nothing"
    they_names = ", ".join(p.full_name for p in cand.give) or "nothing"
    closeness = "Closest available" if value_even < 0.85 else "Even split"
    why = (
        f"{closeness} on trade value (ranks + positional VOR), not raw points"
        f": {give_mkt:.0f} vs {recv_mkt:.0f}. "
        f"You get {you_names}"
        + (f" ({user.primary_need} help)" if you_need else "")
        + f"; they get {they_names}"
        + (f" ({partner.primary_need} help)" if they_need else "")
        + "."
    )
    return {
        "even_score": round(even_score, 3),
        "value_even": round(value_even, 3),
        "your_trade_grade": your_grade,
        "their_trade_grade": their_grade,
        "your_weekly_delta": round(you_delta, 2),
        "their_weekly_delta": round(they_delta, 2),
        "you_need_filled": you_need,
        "they_need_filled": they_need,
        "you_value_ratio": round(you_ratio, 3),
        "their_value_ratio": round(they_ratio, 3),
        "tilt": tilt,
        "why": why,
    }


def generate_even_candidates(
    user: RosterIntel,
    partners: list[RosterIntel],
    *,
    max_per_partner: int = 16,
    limit: int | None = None,
    anchor_player_id: str | None = None,
    anchor_team_id: str | None = None,
    market_values: dict[str, dict] | None = None,
    ctx=None,
) -> list[tuple[TradeCandidate, dict]]:
    """Return distinct, need-aware deals — mixed partners and package shapes."""
    ranked: list[tuple[TradeCandidate, dict]] = []
    seen: set[tuple] = set()
    owner = None
    if anchor_player_id:
        for team in partners:
            if any(p.player_id == anchor_player_id for p in team.players):
                owner = team
                break
        if owner is None and any(p.player_id == anchor_player_id for p in user.players):
            owner = user
    pool = [p for p in partners if p.team_id != user.team_id]
    if anchor_team_id and anchor_team_id != user.team_id:
        pool = [p for p in pool if p.team_id == anchor_team_id]
    elif owner is not None and owner.team_id != user.team_id:
        pool = [p for p in pool if p.team_id == owner.team_id]

    for partner in pool:
        require_give = (
            anchor_player_id
            if owner is not None and owner.team_id == user.team_id
            else None
        )
        require_recv = (
            anchor_player_id
            if owner is not None and owner.team_id == partner.team_id
            else None
        )
        if anchor_player_id and not require_give and not require_recv:
            continue
        compat = compatibility_score(user, partner)
        for cand in generate_candidates(
            user,
            partner,
            compatibility=compat["score"],
            max_per_partner=max_per_partner,
            require_give_id=require_give,
            require_recv_id=require_recv,
            prefer_even=True,
            ctx=ctx,
        ):
            ids = cand.player_ids()
            if ids in seen:
                continue
            scored = score_even_trade(
                user,
                partner,
                cand,
                market_values=market_values,
                ctx=ctx,
            )
            if scored is None:
                continue
            if scored["value_even"] < 0.78:
                continue
            if _elite_mismatch(cand.give, cand.receive, market_values):
                continue
            if min(scored["you_value_ratio"], scored["their_value_ratio"]) < 0.72:
                continue
            anchored_pkg = bool(require_give or require_recv)
            if not anchored_pkg:
                if _pointless_lateral(user, cand):
                    continue
                if _sends_primary_hole(user, cand.give, cand.receive):
                    continue
                if _sends_primary_hole(partner, cand.receive, cand.give):
                    continue
            scored["interest"] = round(_deal_interest(user, cand, scored), 4)
            seen.add(ids)
            ranked.append((cand, scored))
    ranked.sort(key=lambda row: (-row[1]["interest"], -row[1]["value_even"], -row[0].compatibility))
    partner_n = max(1, len(pool))
    anchored = bool(anchor_player_id or (anchor_team_id and anchor_team_id != user.team_id))
    if anchored:
        per_partner = limit if limit is not None else max_per_partner
    elif partner_n >= (limit or 4):
        per_partner = 1
    else:
        per_partner = max(1, -(-(limit or 4) // partner_n))
    diversified = diversify_trades(
        ranked,
        limit=limit if limit is not None else min(len(ranked), max(12, (limit or 4) * 3)),
        max_per_partner=per_partner,
        reserved_ids={anchor_player_id} if anchor_player_id else None,
    )
    return diversified


def apply_trade(roster: Roster, give_ids: set[str], receive: list[RosterPlayerView]) -> Roster:
    kept = [p for p in roster.players if p.player_id not in give_ids]
    incoming = []
    for p in receive:
        incoming.append(
            RosterPlayerView(
                player_id=p.player_id,
                full_name=p.full_name,
                position=p.position,
                slot="BN",
                status=p.status,
                bye_week=p.bye_week,
                projected_points=p.projected_points,
                floor_points=p.floor_points,
                ceiling_points=p.ceiling_points,
                nfl_team=p.nfl_team,
                search_rank=p.search_rank,
                age=p.age,
                draft_year=p.draft_year,
            )
        )
    return Roster(
        team_id=roster.team_id,
        week=roster.week,
        season=roster.season,
        players=[*kept, *incoming],
    )
