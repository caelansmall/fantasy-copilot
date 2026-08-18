"""ESPN Fantasy adapter — cookie auth (SWID + espn_s2)."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import httpx

from app.adapters.base import LeagueRaw, RosterRaw, TransactionRaw
from app.config import get_settings
from app.schemas.league_config import RosterConfig, ScoringConfig

# ESPN scoring item type IDs → canonical keys (common subset)
ESPN_STAT_MAP: dict[int, str] = {
    3: "pass_yd",
    4: "pass_td",
    20: "int",
    24: "rush_yd",
    25: "rush_td",
    42: "rec_yd",
    43: "rec_td",
    53: "rec",
    72: "fum_lost",
}

ESPN_SLOT_MAP: dict[int, str] = {
    0: "QB",
    2: "RB",
    4: "WR",
    6: "TE",
    16: "DEF",
    17: "K",
    23: "FLEX",
    20: "BN",
    21: "IR",
}


class EspnAdapter:
    def __init__(
        self,
        *,
        swid: str,
        espn_s2: str,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self._swid = swid
        self._espn_s2 = espn_s2
        self._owns = client is None
        self._client = client or httpx.AsyncClient(
            base_url=get_settings().espn_base_url,
            timeout=httpx.Timeout(60.0, connect=15.0),
            cookies={"SWID": swid, "espn_s2": espn_s2},
            headers={"User-Agent": "fantasy-copilot/0.1"},
        )

    async def aclose(self) -> None:
        if self._owns:
            await self._client.aclose()

    async def fetch_league(self, external_id: str) -> LeagueRaw:
        # external_id format: "{leagueId}" or "{leagueId}:{season}"
        league_id, season = _parse_espn_id(external_id)
        data = await self._get(
            f"/seasons/{season}/segments/0/leagues/{league_id}",
            params={"view": ["mSettings", "mTeam"]},
        )
        settings = data.get("settings") or {}
        scoring = settings.get("scoringSettings") or {}
        roster = settings.get("rosterSettings") or {}
        name = settings.get("name") or data.get("settings", {}).get("name") or "ESPN League"
        teams = data.get("teams") or []
        return LeagueRaw(
            external_id=f"{league_id}:{season}",
            name=name,
            season=int(season),
            total_rosters=len(teams) or int(settings.get("size") or 0),
            scoring_settings=scoring,
            roster_positions=_espn_roster_positions(roster),
            settings=settings,
            raw=data,
        )

    async def fetch_scoring_settings(self, external_id: str) -> dict[str, Any]:
        league = await self.fetch_league(external_id)
        return league.scoring_settings

    async def fetch_rosters(self, external_id: str) -> list[RosterRaw]:
        league_id, season = _parse_espn_id(external_id)
        data = await self._get(
            f"/seasons/{season}/segments/0/leagues/{league_id}",
            params={"view": ["mRoster", "mTeam"]},
        )
        out: list[RosterRaw] = []
        for team in data.get("teams") or []:
            roster = team.get("roster") or {}
            entries = roster.get("entries") or []
            player_ids: list[str] = []
            starters: list[str] = []
            for entry in entries:
                pid = str((entry.get("playerId") or entry.get("playerId")))
                if not pid or pid == "None":
                    continue
                player_ids.append(pid)
                slot = int(entry.get("lineupSlotId") or 20)
                if slot not in (20, 21):  # not bench/IR
                    starters.append(pid)
            out.append(
                RosterRaw(
                    external_id=str(team.get("id")),
                    owner_external_id=str(team.get("primaryOwner") or team.get("id")),
                    player_ids=player_ids,
                    starters=starters,
                    metadata={
                        "abbrev": team.get("abbrev"),
                        "name": team.get("name") or team.get("location"),
                    },
                )
            )
        return out

    async def fetch_transactions(
        self, external_id: str, since: datetime
    ) -> list[TransactionRaw]:
        _ = external_id, since
        return []

    async def normalize_scoring(self, raw: dict[str, Any]) -> ScoringConfig:
        multipliers: dict[str, float] = {}
        for item in raw.get("scoringItems") or []:
            stat_id = item.get("statId")
            points = item.get("points")
            if stat_id is None or points is None:
                continue
            key = ESPN_STAT_MAP.get(int(stat_id))
            if key:
                multipliers[key] = float(points)
        if "rec" not in multipliers:
            multipliers.setdefault("rec", 0.0)
        return ScoringConfig(multipliers=multipliers)

    async def normalize_roster_config(self, raw: dict[str, Any]) -> RosterConfig:
        positions = list(raw.get("roster_positions") or raw if isinstance(raw, list) else [])
        if isinstance(raw, dict) and "roster_positions" in raw:
            positions = list(raw["roster_positions"])
        starting: dict[str, int] = {}
        bench = 0
        ir = 0
        for pos in positions:
            if pos in ("BN", "BENCH"):
                bench += 1
            elif pos == "IR":
                ir += 1
            else:
                starting[pos] = starting.get(pos, 0) + 1
        return RosterConfig(
            starting_slots=starting or {"QB": 1, "RB": 2, "WR": 2, "TE": 1, "FLEX": 1},
            bench_size=bench or 6,
            ir_spots=ir,
            flex_eligible=["RB", "WR", "TE"],
            total_roster_size=len(positions) if positions else None,
        )

    async def _get(self, path: str, params: dict | None = None) -> Any:
        # ESPN wants repeated view params
        query = params or {}
        if isinstance(query.get("view"), list):
            # httpx supports list values
            pass
        resp = await self._client.get(path, params=query)
        resp.raise_for_status()
        return resp.json()


def _parse_espn_id(external_id: str) -> tuple[str, int]:
    text = external_id.strip()
    if ":" in text:
        lid, season = text.split(":", 1)
        return lid, int(season)
    return text, datetime.now(tz=UTC).year


def _espn_roster_positions(roster_settings: dict[str, Any]) -> list[str]:
    slot_counts = roster_settings.get("lineupSlotCounts") or {}
    positions: list[str] = []
    for slot_id, count in slot_counts.items():
        label = ESPN_SLOT_MAP.get(int(slot_id), f"SLOT_{slot_id}")
        positions.extend([label] * int(count))
    return positions
