"""Cross-source player market ranks for even trades.

Sleeper search rank is only one input. We also pull Fantasy Football Calculator
ADP and ESPN ownership/rank, then blend with this league's scored projection.
"""

from __future__ import annotations

import json
import re
from typing import Any

import httpx

from app.config import get_settings
from app.core.league_context import LeagueContext
from app.engines.base import RosterPlayerView
from app.scoring.engine import league_replacement_weekly
from app.scoring.positional_value import canonical_position, talent_score

_SUFFIX = re.compile(r"\b(jr|sr|iii|ii|iv|v)\b\.?", re.I)

# Weekly points at replacement (approx. QB12 / RB24 / WR24 / TE12). QBs score
# more raw points, so trade value must use surplus over these — not totals.
REPLACEMENT_WEEKLY: dict[str, float] = {
    "QB": 16.0,
    "RB": 8.5,
    "WR": 8.0,
    "TE": 6.0,
    "K": 7.0,
    "DEF": 7.0,
}


def normalize_name(name: str | None) -> str:
    n = (name or "").lower()
    n = n.replace(".", " ").replace("'", "").replace("-", " ")
    n = _SUFFIX.sub("", n)
    return " ".join(n.split())


def positional_vor(player: RosterPlayerView, ctx: LeagueContext | None = None) -> float:
    pos = canonical_position(player.position)
    if ctx is not None:
        repl = league_replacement_weekly(ctx, pos)
    else:
        repl = REPLACEMENT_WEEKLY.get(pos, 8.0)
    return float(player.projected_points) - repl


def vor_to_score(vor: float) -> float:
    return round(max(8.0, min(100.0, 50.0 + vor * 5.5)), 2)


def rank_to_score(rank: float | None, *, pool: int = 220) -> float | None:
    if rank is None:
        return None
    r = max(1.0, float(rank))
    return round(max(8.0, min(100.0, 100.0 * (1.0 - (r - 1.0) / pool))), 2)


def _ffc_scoring(ctx: LeagueContext) -> str:
    rec = float((ctx.scoring.multipliers or {}).get("rec") or 0)
    if rec >= 0.9:
        return "ppr"
    if rec >= 0.4:
        return "half-ppr"
    return "standard"


async def load_market_index(ctx: LeagueContext) -> dict[str, dict[str, Any]]:
    """name → {ffc_adp, espn_rank, sources}."""
    cached = await _redis_get(f"market:index:{ctx.season.current_season}:{_ffc_scoring(ctx)}")
    if cached:
        return cached
    index: dict[str, dict[str, Any]] = {}
    await _merge_ffc(index, ctx)
    await _merge_espn(index, ctx)
    if index:
        await _redis_set(
            f"market:index:{ctx.season.current_season}:{_ffc_scoring(ctx)}",
            index,
            ttl_seconds=60 * 60 * 12,
        )
    return index


def consensus_for_player(
    player: RosterPlayerView,
    market: dict[str, dict[str, Any]],
    ctx: LeagueContext | None = None,
) -> dict[str, Any]:
    """Trade value 0–100. Overall ranks dominate; weekly points are league VOR."""
    ext = market.get(normalize_name(player.full_name)) or {}
    rank_scores: list[float] = []
    sources: dict[str, float | int] = {}
    ranks: list[float] = []

    if player.search_rank:
        sources["sleeper_rank"] = int(player.search_rank)
        ranks.append(float(player.search_rank))
        s = rank_to_score(player.search_rank)
        if s is not None:
            rank_scores.append(s)
    ffc = ext.get("ffc_adp")
    if ffc is not None:
        sources["ffc_adp"] = round(float(ffc), 1)
        ranks.append(float(ffc))
        s = rank_to_score(float(ffc))
        if s is not None:
            rank_scores.append(s)
    espn = ext.get("espn_rank")
    if espn is not None:
        sources["espn_rank"] = int(espn)
        ranks.append(float(espn))
        s = rank_to_score(float(espn))
        if s is not None:
            rank_scores.append(s)

    vor = positional_vor(player, ctx)
    vor_score = vor_to_score(vor)
    talent = talent_score(player.search_rank, player.position, ctx)
    sources["league_proj"] = round(player.projected_points, 1)
    sources["vor"] = round(vor, 2)

    if rank_scores:
        value = 0.55 * (sum(rank_scores) / len(rank_scores)) + 0.25 * talent + 0.20 * vor_score
    else:
        value = 0.55 * talent + 0.45 * vor_score
    if ctx is not None and canonical_position(player.position) == "TE":
        tep = ctx.scoring.te_reception_bonus()
        if tep:
            value *= 1.0 + min(0.28, tep * 0.16)
            sources["te_premium"] = round(tep, 2)

    return {
        "value": round(value, 2),
        "sources": sources,
        "source_count": len(sources),
        "best_rank": int(min(ranks)) if ranks else player.search_rank,
        "vor": round(vor, 2),
    }


def values_for_players(
    players: list[RosterPlayerView],
    market: dict[str, dict[str, Any]],
    ctx: LeagueContext | None = None,
) -> dict[str, dict[str, Any]]:
    return {p.player_id: consensus_for_player(p, market, ctx) for p in players}


async def _merge_ffc(index: dict[str, dict[str, Any]], ctx: LeagueContext) -> None:
    scoring = _ffc_scoring(ctx)
    year = ctx.season.current_season
    teams = ctx.season.teams_in_league or 12
    for season in (year, year - 1):
        url = (
            f"https://fantasyfootballcalculator.com/api/v1/adp/{scoring}"
            f"?teams={int(teams)}&year={int(season)}"
        )
        data = await _get_json(url)
        players = (data or {}).get("players") if isinstance(data, dict) else None
        if not players:
            continue
        for row in players:
            if not isinstance(row, dict):
                continue
            key = normalize_name(str(row.get("name") or ""))
            if not key:
                continue
            adp = row.get("adp")
            try:
                adp_f = float(adp)
            except (TypeError, ValueError):
                continue
            index.setdefault(key, {})["ffc_adp"] = adp_f
        return


async def _merge_espn(index: dict[str, dict[str, Any]], ctx: LeagueContext) -> None:
    season = ctx.season.current_season
    url = (
        f"{get_settings().espn_base_url}/seasons/{int(season)}"
        f"/segments/0/leaguedefaults/3?view=kona_player_info"
    )
    filt = {
        "players": {
            "limit": 400,
            "sortDraftRanks": {
                "sortPriority": 1,
                "sortAsc": True,
                "value": "PPR",
            },
        }
    }
    data = await _get_json(
        url,
        headers={
            "X-Fantasy-Filter": json.dumps(filt),
            "Accept": "application/json",
        },
    )
    players = (data or {}).get("players") if isinstance(data, dict) else None
    if not players:
        return
    for i, row in enumerate(players, start=1):
        if not isinstance(row, dict):
            continue
        player = row.get("player") if isinstance(row.get("player"), dict) else row
        name = player.get("fullName") or ""
        key = normalize_name(str(name))
        if not key:
            continue
        ranks = player.get("draftRanksByRankType") or {}
        ppr = ranks.get("PPR") if isinstance(ranks, dict) else None
        rank = None
        if isinstance(ppr, dict):
            rank = ppr.get("rank")
        if rank is None:
            rank = i
        try:
            rank_i = int(rank)
        except (TypeError, ValueError):
            rank_i = i
        index.setdefault(key, {})["espn_rank"] = rank_i


async def _get_json(url: str, headers: dict[str, str] | None = None) -> dict[str, Any] | None:
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(8.0, connect=4.0)) as client:
            resp = await client.get(url, headers=headers)
            if resp.status_code >= 400:
                return None
            data = resp.json()
            return data if isinstance(data, dict) else None
    except Exception:
        return None


async def _redis_get(key: str) -> dict[str, Any] | None:
    try:
        import redis.asyncio as redis

        client = redis.from_url(get_settings().redis_url, decode_responses=True)
        try:
            raw = await client.get(key)
            return json.loads(raw) if raw else None
        finally:
            await client.aclose()
    except Exception:
        return None


async def _redis_set(key: str, value: dict[str, Any], *, ttl_seconds: int) -> None:
    try:
        import redis.asyncio as redis

        client = redis.from_url(get_settings().redis_url, decode_responses=True)
        try:
            await client.set(key, json.dumps(value), ex=ttl_seconds)
        finally:
            await client.aclose()
    except Exception:
        return
