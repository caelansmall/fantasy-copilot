"""Yahoo Fantasy Sports adapter — OAuth2 bearer token."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any
from xml.etree import ElementTree as ET

import httpx

from app.adapters.base import LeagueRaw, RosterRaw, TransactionRaw
from app.schemas.league_config import RosterConfig, ScoringConfig

YAHOO_API = "https://fantasysports.yahooapis.com/fantasy/v2"

# Yahoo stat_id → canonical (common NFL)
YAHOO_STAT_MAP: dict[str, str] = {
    "4": "pass_yd",
    "5": "pass_td",
    "6": "int",
    "9": "rush_yd",
    "10": "rush_td",
    "11": "rec",
    "12": "rec_yd",
    "13": "rec_td",
    "18": "fum_lost",
}


class YahooAdapter:
    def __init__(
        self,
        *,
        access_token: str,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self._token = access_token
        self._owns = client is None
        self._client = client or httpx.AsyncClient(
            base_url=YAHOO_API,
            timeout=httpx.Timeout(60.0, connect=15.0),
            headers={"Authorization": f"Bearer {access_token}"},
        )

    async def aclose(self) -> None:
        if self._owns:
            await self._client.aclose()

    async def fetch_league(self, external_id: str) -> LeagueRaw:
        # external_id = Yahoo league key e.g. "461.l.12345"
        xml = await self._get_xml(f"/league/{external_id}")
        league = xml.find(".//{*}league")
        if league is None:
            raise ValueError("Yahoo league not found")
        name = _text(league, "name") or "Yahoo League"
        season = int(_text(league, "season") or datetime.now(tz=UTC).year)
        teams = int(_text(league, "num_teams") or 0)
        scoring_type = _text(league, "scoring_type") or "head"
        return LeagueRaw(
            external_id=external_id,
            name=name,
            season=season,
            total_rosters=teams,
            scoring_settings={"scoring_type": scoring_type},
            roster_positions=[],
            settings={"scoring_type": scoring_type},
            raw={"name": name, "season": season},
        )

    async def fetch_scoring_settings(self, external_id: str) -> dict[str, Any]:
        xml = await self._get_xml(f"/league/{external_id}/settings")
        multipliers: dict[str, float] = {}
        for stat in xml.findall(".//{*}stat"):
            sid = _text(stat, "stat_id")
            value = _text(stat, "value")
            if sid and value is not None and sid in YAHOO_STAT_MAP:
                try:
                    multipliers[YAHOO_STAT_MAP[sid]] = float(value)
                except ValueError:
                    continue
        return {"multipliers": multipliers, "raw": True}

    async def fetch_rosters(self, external_id: str) -> list[RosterRaw]:
        xml = await self._get_xml(f"/league/{external_id}/teams/roster")
        out: list[RosterRaw] = []
        for team in xml.findall(".//{*}team"):
            team_key = _text(team, "team_key") or ""
            team_id = team_key.split(".")[-1] if team_key else _text(team, "team_id")
            players: list[str] = []
            starters: list[str] = []
            for player in team.findall(".//{*}player"):
                pid = _text(player, "player_id") or _text(player, "player_key")
                if not pid:
                    continue
                players.append(pid)
                selected = player.find(".//{*}selected_position")
                pos = _text(selected, "position") if selected is not None else None
                if pos and pos not in ("BN", "IR"):
                    starters.append(pid)
            out.append(
                RosterRaw(
                    external_id=str(team_id),
                    owner_external_id=_text(team, "team_key"),
                    player_ids=players,
                    starters=starters,
                    metadata={"name": _text(team, "name")},
                )
            )
        return out

    async def fetch_transactions(
        self, external_id: str, since: datetime
    ) -> list[TransactionRaw]:
        _ = external_id, since
        return []

    async def normalize_scoring(self, raw: dict[str, Any]) -> ScoringConfig:
        if "multipliers" in raw and isinstance(raw["multipliers"], dict):
            return ScoringConfig(multipliers={k: float(v) for k, v in raw["multipliers"].items()})
        # raw may already be scoring_settings from fetch_league
        return ScoringConfig(multipliers={"rec": 0.0, "pass_td": 4.0, "rush_td": 6.0, "rec_td": 6.0})

    async def normalize_roster_config(self, raw: dict[str, Any]) -> RosterConfig:
        _ = raw
        return RosterConfig(
            starting_slots={"QB": 1, "RB": 2, "WR": 2, "TE": 1, "FLEX": 1, "K": 1, "DEF": 1},
            bench_size=6,
            ir_spots=1,
            flex_eligible=["RB", "WR", "TE"],
            total_roster_size=15,
        )

    async def _get_xml(self, path: str) -> ET.Element:
        resp = await self._client.get(path, params={"format": "xml"})
        resp.raise_for_status()
        return ET.fromstring(resp.text)


def _text(el: ET.Element | None, tag: str) -> str | None:
    if el is None:
        return None
    node = el.find(f"{{*}}{tag}")
    if node is None or node.text is None:
        return None
    return node.text.strip()
