from __future__ import annotations

from typing import Any, Protocol

from pydantic import BaseModel, ConfigDict, Field

from app.core.league_context import LeagueContext


class RosterPlayerView(BaseModel):
    model_config = ConfigDict(extra="forbid")

    player_id: str
    full_name: str
    position: str
    slot: str
    status: str | None = None
    bye_week: int | None = None
    projected_points: float = 0.0
    floor_points: float | None = None
    ceiling_points: float | None = None
    stddev: float | None = None
    nfl_team: str | None = None
    search_rank: int | None = None
    age: int | None = None
    draft_year: int | None = None


class Roster(BaseModel):
    model_config = ConfigDict(extra="forbid")

    team_id: str
    week: int
    season: int
    players: list[RosterPlayerView] = Field(default_factory=list)


class ExternalContext(BaseModel):
    model_config = ConfigDict(extra="allow")

    underdog: bool = False
    spread: float | None = None
    league_vor_samples: dict[str, list[float]] = Field(default_factory=dict)


class RecommendationResult(BaseModel):
    model_config = ConfigDict(extra="allow")

    config_version_id: str
    summary: str
    data: dict[str, Any] = Field(default_factory=dict)


class PlayerStatsProvider(Protocol):
    async def get_raw_stats(self, player_id: str, week: int, season: int) -> dict[str, float]: ...


class ProjectionProvider(Protocol):
    async def get_projection_points(
        self, ctx: LeagueContext, player_id: str, week: int, season: int
    ) -> float: ...


class RecommendationEngine(Protocol):
    async def run(
        self,
        ctx: LeagueContext,
        roster: Roster,
        stats: PlayerStatsProvider,
        projections: ProjectionProvider,
        context: ExternalContext,
    ) -> RecommendationResult: ...
