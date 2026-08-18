from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import httpx

from app.adapters.base import LeagueRaw, RosterRaw, TransactionRaw
from app.config import get_settings
from app.schemas.league_config import (
    CustomScoringRule,
    RosterConfig,
    ScoringConfig,
)

# Explicit Sleeper scoring_settings key → canonical multiplier key
SLEEPER_SCORING_MAP: dict[str, str] = {
    "pass_yd": "pass_yd",
    "pass_td": "pass_td",
    "pass_int": "int",
    "pass_2pt": "pass_2pt",
    "rush_yd": "rush_yd",
    "rush_td": "rush_td",
    "rush_2pt": "rush_2pt",
    "rec": "rec",
    "rec_yd": "rec_yd",
    "rec_td": "rec_td",
    "rec_2pt": "rec_2pt",
    "fum_lost": "fum_lost",
    "fgm": "fgm",
    "fgm_0_19": "fgm_0_19",
    "fgm_20_29": "fgm_20_29",
    "fgm_30_39": "fgm_30_39",
    "fgm_40_49": "fgm_40_49",
    "fgm_50p": "fgm_50p",
    "xpm": "xpm",
    "def_td": "def_td",
    "def_st_td": "def_st_td",
    "sack": "sack",
    "safe": "safe",
    "int": "def_int",
    "fum_rec": "fum_rec",
    "pts_allow_0": "pts_allow_0",
    "bonus_rec_te": "bonus_rec_te",
    "bonus_rush_yd_100": "bonus_rush_yd_100",
    "bonus_rec_yd_100": "bonus_rec_yd_100",
    "bonus_pass_yd_300": "bonus_pass_yd_300",
}

SLEEPER_THRESHOLD_BONUSES: dict[str, tuple[str, float]] = {
    "bonus_rush_yd_100": ("rush_yd", 100.0),
    "bonus_rec_yd_100": ("rec_yd", 100.0),
    "bonus_pass_yd_300": ("pass_yd", 300.0),
}


class SleeperAdapter:
    def __init__(self, client: httpx.AsyncClient | None = None) -> None:
        self._owns_client = client is None
        self._client = client or httpx.AsyncClient(
            base_url=get_settings().sleeper_base_url,
            timeout=httpx.Timeout(120.0, connect=15.0),
        )
        self._players_cache: dict[str, dict[str, Any]] | None = None

    async def aclose(self) -> None:
        if self._owns_client:
            await self._client.aclose()

    async def fetch_nfl_players(self) -> dict[str, dict[str, Any]]:
        """Full Sleeper NFL player dictionary (large). Prefer Redis-backed cache."""
        if self._players_cache is not None:
            return self._players_cache

        cached = await _redis_get_json("sleeper:players:nfl")
        if cached is not None:
            self._players_cache = cached
            return cached

        data = await self._get("/players/nfl")
        if not isinstance(data, dict):
            return {}
        # Store a trimmed projection for Redis size / speed
        trimmed: dict[str, dict[str, Any]] = {}
        for pid, row in data.items():
            if not isinstance(row, dict):
                continue
            fantasy_positions = row.get("fantasy_positions") or []
            position = row.get("position") or (
                fantasy_positions[0] if fantasy_positions else "FLEX"
            )
            bye = row.get("bye_week")
            if isinstance(bye, dict):
                bye = next((v for v in bye.values() if isinstance(v, int)), None)
            rank = row.get("search_rank")
            try:
                rank_i = int(rank) if rank is not None else None
            except (TypeError, ValueError):
                rank_i = None
            trimmed[str(pid)] = {
                "full_name": row.get("full_name")
                or " ".join(
                    x for x in [row.get("first_name"), row.get("last_name")] if x
                ).strip()
                or f"Player {pid}",
                "position": position,
                "team": row.get("team"),
                "status": row.get("status") or "Active",
                "injury_status": row.get("injury_status"),
                "bye_week": bye if isinstance(bye, int) else None,
                "birth_date": row.get("birth_date"),
                "years_exp": row.get("years_exp"),
                "search_rank": rank_i,
                "active": row.get("active"),
            }
        self._players_cache = trimmed
        await _redis_set_json("sleeper:players:nfl", trimmed, ttl_seconds=60 * 60 * 24)
        return trimmed

    async def fetch_league(self, external_id: str) -> LeagueRaw:
        data = await self._get(f"/league/{external_id}")
        return LeagueRaw(
            external_id=str(data["league_id"]),
            name=data.get("name") or "Sleeper League",
            season=int(data.get("season") or 0),
            total_rosters=int(data.get("total_rosters") or 0),
            scoring_settings=data.get("scoring_settings") or {},
            roster_positions=list(data.get("roster_positions") or []),
            settings=data.get("settings") or {},
            raw=data,
        )

    async def fetch_scoring_settings(self, external_id: str) -> dict[str, Any]:
        league = await self.fetch_league(external_id)
        return league.scoring_settings

    async def fetch_users(self, external_id: str) -> list[dict[str, Any]]:
        return await self._get(f"/league/{external_id}/users")

    async def fetch_rosters(self, external_id: str) -> list[RosterRaw]:
        rows = await self._get(f"/league/{external_id}/rosters")
        result: list[RosterRaw] = []
        for row in rows:
            result.append(
                RosterRaw(
                    external_id=str(row.get("roster_id")),
                    owner_external_id=str(row["owner_id"]) if row.get("owner_id") else None,
                    player_ids=[str(p) for p in (row.get("players") or [])],
                    starters=[str(p) for p in (row.get("starters") or []) if p],
                    reserve=[str(p) for p in (row.get("reserve") or []) if p],
                    taxi=[str(p) for p in (row.get("taxi") or []) if p],
                    metadata=row.get("metadata") or {},
                )
            )
        return result

    async def fetch_league_drafts(self, league_external_id: str) -> list[dict[str, Any]]:
        rows = await self._get(f"/league/{league_external_id}/drafts")
        return list(rows or [])

    async def fetch_draft(self, draft_id: str) -> dict[str, Any]:
        data = await self._get(f"/draft/{draft_id}")
        return data if isinstance(data, dict) else {}

    async def fetch_draft_picks(self, draft_id: str) -> list[dict[str, Any]]:
        rows = await self._get(f"/draft/{draft_id}/picks")
        return list(rows or [])

    async def fetch_transactions(self, external_id: str, since: datetime) -> list[TransactionRaw]:
        # Sleeper is week-scoped; fetch current week and filter by timestamp
        league = await self.fetch_league(external_id)
        week = int((league.settings or {}).get("leg") or 1)
        rows = await self._get(f"/league/{external_id}/transactions/{week}")
        out: list[TransactionRaw] = []
        since_ts = since.timestamp() * 1000
        for row in rows:
            created = float(row.get("created") or 0)
            if created < since_ts:
                continue
            out.append(
                TransactionRaw(
                    external_id=str(row.get("transaction_id")),
                    type=str(row.get("type") or "unknown"),
                    occurred_at=datetime.fromtimestamp(created / 1000, tz=UTC),
                    payload=row,
                )
            )
        return out

    async def normalize_scoring(self, raw: dict[str, Any]) -> ScoringConfig:
        multipliers: dict[str, float] = {}
        custom_rules: list[CustomScoringRule] = []
        for sleeper_key, value in raw.items():
            if value is None:
                continue
            try:
                numeric = float(value)
            except (TypeError, ValueError):
                continue
            if sleeper_key in SLEEPER_THRESHOLD_BONUSES and numeric != 0:
                stat_key, threshold = SLEEPER_THRESHOLD_BONUSES[sleeper_key]
                custom_rules.append(
                    CustomScoringRule(
                        name=sleeper_key,
                        stat_key=stat_key,
                        threshold=threshold,
                        bonus=numeric,
                        comparison="gte",
                    )
                )
                continue
            canonical = SLEEPER_SCORING_MAP.get(sleeper_key, sleeper_key)
            multipliers[canonical] = numeric
        return ScoringConfig(multipliers=multipliers, custom_rules=custom_rules)

    async def normalize_roster_config(self, raw: dict[str, Any]) -> RosterConfig:
        positions = list(raw.get("roster_positions") or [])
        starting_slots: dict[str, int] = {}
        bench_size = 0
        ir_spots = 0
        taxi_spots = 0
        slot_aliases = {
            "SUPER_FLEX": "SUPERFLEX",
            "SFLX": "SUPERFLEX",
            "WRRB_FLEX": "FLEX",
            "REC_FLEX": "FLEX",
        }
        for pos in positions:
            if pos in ("BN", "BENCH"):
                bench_size += 1
            elif pos in ("IR", "RESERVE"):
                ir_spots += 1
            elif pos == "TAXI":
                taxi_spots += 1
            else:
                slot = slot_aliases.get(pos, pos)
                starting_slots[slot] = starting_slots.get(slot, 0) + 1

        flex_eligible = ["RB", "WR", "TE"]
        superflex_eligible = ["QB", "RB", "WR", "TE"]
        return RosterConfig(
            starting_slots=starting_slots,
            bench_size=bench_size,
            ir_spots=ir_spots,
            taxi_spots=taxi_spots,
            flex_eligible=flex_eligible,
            superflex_eligible=superflex_eligible,
            total_roster_size=len(positions) if positions else None,
        )

    async def _get(self, path: str) -> Any:
        resp = await self._client.get(path)
        resp.raise_for_status()
        return resp.json()


async def _redis_get_json(key: str) -> dict[str, Any] | None:
    try:
        import json

        import redis.asyncio as redis

        client = redis.from_url(get_settings().redis_url, decode_responses=True)
        try:
            raw = await client.get(key)
            return json.loads(raw) if raw else None
        finally:
            await client.aclose()
    except Exception:
        return None


async def _redis_set_json(key: str, value: dict[str, Any], *, ttl_seconds: int) -> None:
    try:
        import json

        import redis.asyncio as redis

        client = redis.from_url(get_settings().redis_url, decode_responses=True)
        try:
            await client.set(key, json.dumps(value), ex=ttl_seconds)
        finally:
            await client.aclose()
    except Exception:
        return
