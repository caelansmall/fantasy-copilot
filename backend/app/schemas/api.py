from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class LeagueConnectRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    platform: str
    external_id_or_url: str
    sleeper_username: str | None = None
    credential_id: str | None = None


class LeagueSummary(BaseModel):
    id: str
    platform: str
    external_id: str
    name: str
    format: str
    config_version_id: str | None
    your_team_id: str | None = None
    your_team_name: str | None = None
    scoring_label: str | None = None
    is_demo: bool = False


class LeagueConnectResponse(LeagueSummary):
    sync: dict[str, Any] = Field(default_factory=dict)


class ClaimTeamRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    team_id: str



class LeagueConfigResponse(BaseModel):
    config_version_id: str
    scoring: dict[str, Any]
    roster: dict[str, Any]
    waivers: dict[str, Any]
    keeper_dynasty: dict[str, Any]
    season: dict[str, Any]


class RosterPlayerOut(BaseModel):
    player_id: str
    full_name: str
    position: str
    slot: str
    status: str | None = None
    bye_week: int | None = None
    projected_points: float = 0.0
    grade: str | None = None
    asset_score: float | None = None


class RosterResponse(BaseModel):
    team_id: str
    week: int
    season: int
    config_version_id: str
    players: list[RosterPlayerOut] = Field(default_factory=list)


class AnalysisResponse(BaseModel):
    config_version_id: str
    summary: str
    grades: dict[str, Any]
    bye_collisions: list[dict[str, Any]] = Field(default_factory=list)
    injury_flags: list[dict[str, Any]] = Field(default_factory=list)


class LineupOptimizeResponse(BaseModel):
    config_version_id: str
    summary: str
    lineup: dict[str, Any]
    next_best: dict[str, Any]
    unused: list[dict[str, Any]] = Field(default_factory=list)
    expected_points: float
    mode: str
    week: int | None = None
    changes: list[dict[str, Any]] = Field(default_factory=list)
    current_points: float | None = None
    optimized_points: float | None = None
