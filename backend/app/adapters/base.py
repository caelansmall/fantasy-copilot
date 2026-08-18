from __future__ import annotations

from datetime import datetime
from typing import Any, Protocol

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.league_config import RosterConfig, ScoringConfig


class LeagueRaw(BaseModel):
    model_config = ConfigDict(extra="allow")

    external_id: str
    name: str
    season: int
    total_rosters: int
    scoring_settings: dict[str, Any] = Field(default_factory=dict)
    roster_positions: list[str] = Field(default_factory=list)
    settings: dict[str, Any] = Field(default_factory=dict)
    raw: dict[str, Any] = Field(default_factory=dict)


class RosterRaw(BaseModel):
    model_config = ConfigDict(extra="allow")

    external_id: str
    owner_external_id: str | None = None
    player_ids: list[str] = Field(default_factory=list)
    starters: list[str] = Field(default_factory=list)
    reserve: list[str] = Field(default_factory=list)
    taxi: list[str] = Field(default_factory=list)
    metadata: dict[str, Any] = Field(default_factory=dict)


class TransactionRaw(BaseModel):
    model_config = ConfigDict(extra="allow")

    external_id: str
    type: str
    occurred_at: datetime
    payload: dict[str, Any] = Field(default_factory=dict)


class PlatformAdapter(Protocol):
    async def fetch_league(self, external_id: str) -> LeagueRaw: ...

    async def fetch_scoring_settings(self, external_id: str) -> dict[str, Any]: ...

    async def fetch_rosters(self, external_id: str) -> list[RosterRaw]: ...

    async def fetch_transactions(
        self, external_id: str, since: datetime
    ) -> list[TransactionRaw]: ...

    async def normalize_scoring(self, raw: dict[str, Any]) -> ScoringConfig: ...

    async def normalize_roster_config(self, raw: dict[str, Any]) -> RosterConfig: ...
