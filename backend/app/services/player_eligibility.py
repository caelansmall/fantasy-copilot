"""Who is actually available to add — current NFL players only."""

from __future__ import annotations

from datetime import date

from app.engines.base import RosterPlayerView
from app.models.player import Player

INACTIVE_STATUSES = {
    "retired",
    "inactive",
    "not_with_team",
    "cut",
    "waived",
    "exempt",
    "physically_unable_to_perform",
    "non_football_injury",
    "nfi",
    "pup",
}

# Last-resort age caps. Famous retirees often stay "Active" in Sleeper search.
_MAX_AGE = {
    "QB": 41,
    "RB": 34,
    "WR": 37,
    "TE": 37,
    "K": 45,
    "DEF": 99,
}


def age_from_birthdate(value: str | date | None, season: int) -> int | None:
    if value is None:
        return None
    if isinstance(value, date):
        return season - value.year
    text = str(value)[:10]
    if len(text) < 4:
        return None
    try:
        return season - int(text[:4])
    except ValueError:
        return None


def _age_allowed(position: str | None, age: int | None) -> bool:
    if age is None:
        return True
    pos = (position or "").upper()
    if pos in ("DST", "D/ST", "D"):
        pos = "DEF"
    return age <= _MAX_AGE.get(pos, 38)


def sleeper_meta_is_current(meta: dict, season: int) -> bool:
    """True if this Sleeper NFL row looks like a player who can be rostered this season."""
    if meta.get("active") is False:
        return False
    team = str(meta.get("team") or "").strip().upper()
    if not team or team in {"FA", "NONE", "RET", "N/A"}:
        return False
    status = str(meta.get("status") or "").lower().replace(" ", "_").replace("/", "_")
    if status in INACTIVE_STATUSES:
        return False
    age = age_from_birthdate(meta.get("birth_date"), season)
    if not _age_allowed(str(meta.get("position") or ""), age):
        return False
    rank = meta.get("search_rank")
    if isinstance(rank, int) and rank >= 4000:
        return False
    return True


def player_is_claimable(player: Player | RosterPlayerView, season: int) -> bool:
    status = str(getattr(player, "status", None) or "").lower().replace(" ", "_")
    if status in INACTIVE_STATUSES:
        return False
    team = str(getattr(player, "nfl_team", None) or "").strip()
    if not team:
        return False
    age = getattr(player, "age", None)
    if age is None and isinstance(player, Player):
        age = age_from_birthdate(player.birthdate, season)
        if age is None and player.draft_year:
            age = max(21, season - player.draft_year + 21)
    if not _age_allowed(getattr(player, "position", None), age):
        return False
    rank = getattr(player, "search_rank", None)
    if isinstance(rank, int) and rank >= 4000:
        return False
    return True
