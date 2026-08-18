from __future__ import annotations

import logging
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

logger = logging.getLogger(__name__)

LeagueFormat = Literal["redraft", "keeper", "dynasty", "best_ball", "guillotine"]
WaiverType = Literal["faab", "rolling", "reverse_standings", "none"]

# Used when a league config never stored K/DEF keys (demo presets, partial syncs)
FALLBACK_MULTIPLIERS: dict[str, float] = {
    "xpm": 1.0,
    "fgm": 3.0,
    "fgm_0_19": 3.0,
    "fgm_20_29": 3.0,
    "fgm_30_39": 3.0,
    "fgm_40_49": 4.0,
    "fgm_50p": 5.0,
    "sack": 1.0,
    "def_int": 2.0,
    "fum_rec": 2.0,
    "def_td": 6.0,
    "safe": 2.0,
    "pts_allow_0": 10.0,
}

# Present on some platforms; 0 unless the league actually sets them
OPTIONAL_ZERO_KEYS = {
    "bonus_rec_te",
    "rec_te",
    "bonus_rush_yd_100",
    "bonus_rec_yd_100",
    "bonus_pass_yd_300",
}


class CustomScoringRule(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str
    stat_key: str
    threshold: float
    bonus: float
    comparison: Literal["gte", "gt", "lte", "lt", "eq"] = "gte"

    def applies(self, raw_stats: dict[str, float]) -> bool:
        value = float(raw_stats.get(self.stat_key, 0) or 0)
        if self.comparison == "gte":
            return value >= self.threshold
        if self.comparison == "gt":
            return value > self.threshold
        if self.comparison == "lte":
            return value <= self.threshold
        if self.comparison == "lt":
            return value < self.threshold
        return value == self.threshold


class ScoringConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    multipliers: dict[str, float] = Field(default_factory=dict)
    custom_rules: list[CustomScoringRule] = Field(default_factory=list)

    def get_multiplier(self, stat_key: str) -> float:
        if stat_key in self.multipliers:
            return float(self.multipliers[stat_key])
        # Kickers / DST are often omitted from skill-position presets
        fallback = FALLBACK_MULTIPLIERS.get(stat_key)
        if fallback is not None:
            return fallback
        if stat_key in OPTIONAL_ZERO_KEYS:
            return 0.0
        logger.warning("Unrecognized scoring stat key: %s", stat_key)
        return 0.0

    def te_reception_bonus(self) -> float:
        """Extra points per TE catch (Sleeper `bonus_rec_te`, Yahoo/ESPN `rec_te`)."""
        m = self.multipliers or {}
        return float(m.get("bonus_rec_te") or m.get("rec_te") or 0.0)

    def reception_value(self, position: str | None = None) -> float:
        rec = float((self.multipliers or {}).get("rec") or 0.0)
        if (position or "").upper() == "TE":
            rec += self.te_reception_bonus()
        return rec


class RosterConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    starting_slots: dict[str, int] = Field(default_factory=dict)
    bench_size: int = 0
    ir_spots: int = 0
    taxi_spots: int = 0
    flex_eligible: list[str] = Field(default_factory=lambda: ["RB", "WR", "TE"])
    superflex_eligible: list[str] = Field(default_factory=lambda: ["QB", "RB", "WR", "TE"])
    total_roster_size: int | None = None

    @property
    def resolved_total_roster_size(self) -> int:
        if self.total_roster_size is not None:
            return self.total_roster_size
        return sum(self.starting_slots.values()) + self.bench_size + self.ir_spots + self.taxi_spots


class WaiverConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    type: WaiverType = "faab"
    faab_budget: int | None = None
    clear_days: int = 1


class KeeperDynastyConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    format: LeagueFormat = "redraft"
    keeper_count: int | None = None
    rookie_draft_rounds: int | None = None
    taxi_squad: bool = False
    # Guillotine / Chopped: bottom team(s) eliminated periodically
    elimination_enabled: bool = False
    teams_eliminated_per_period: int = 1
    weeks_until_next_cut: int | None = None
    prefer_floor_waivers: bool = False


class SeasonConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    teams_in_league: int
    regular_season_weeks: int = 14
    playoff_start_week: int = 15
    playoff_teams: int = 4
    current_season: int
    current_week: int = 1


class LeagueConfigBundle(BaseModel):
    model_config = ConfigDict(extra="forbid")

    scoring: ScoringConfig
    roster: RosterConfig
    waivers: WaiverConfig
    keeper_dynasty: KeeperDynastyConfig
    season: SeasonConfig

    @model_validator(mode="after")
    def validate_bundle(self) -> LeagueConfigBundle:
        starting = sum(self.roster.starting_slots.values())
        total = self.roster.resolved_total_roster_size
        if starting > total:
            raise ValueError("Sum of starting slot counts must be <= total roster size")

        flex = self.roster.starting_slots.get("FLEX", 0)
        if flex and not self.roster.flex_eligible:
            raise ValueError("FLEX slot requires flex_eligible positions")

        sflex = (
            self.roster.starting_slots.get("SUPERFLEX", 0)
            or self.roster.starting_slots.get("SUPER_FLEX", 0)
        )
        if sflex and "QB" not in self.roster.superflex_eligible:
            raise ValueError("SUPERFLEX must include QB in superflex_eligible")

        if self.waivers.type == "faab":
            if self.waivers.faab_budget is None or self.waivers.faab_budget <= 0:
                raise ValueError("faab_budget required and > 0 when waivers.type == faab")

        fmt = self.keeper_dynasty.format
        if fmt in ("keeper", "dynasty"):
            if self.keeper_dynasty.keeper_count is None or self.keeper_dynasty.keeper_count < 0:
                raise ValueError("keeper_count required and >= 0 for keeper/dynasty formats")
        if fmt == "dynasty" and (
            self.keeper_dynasty.rookie_draft_rounds is None
            or self.keeper_dynasty.rookie_draft_rounds < 1
        ):
            raise ValueError("rookie_draft_rounds required for dynasty format")

        if self.season.playoff_teams > self.season.teams_in_league:
            raise ValueError("playoff_teams must be <= teams_in_league")
        if self.season.playoff_start_week > self.season.regular_season_weeks + 1:
            raise ValueError(
                "playoff_start_week must be within or immediately after regular season"
            )
        if self.season.playoff_start_week <= 0:
            raise ValueError("playoff_start_week must be positive")

        return self

    def to_storage_dicts(self) -> dict[str, dict[str, Any]]:
        return {
            "scoring_json": self.scoring.model_dump(mode="json"),
            "roster_json": self.roster.model_dump(mode="json"),
            "waivers_json": self.waivers.model_dump(mode="json"),
            "keeper_dynasty_json": self.keeper_dynasty.model_dump(mode="json"),
            "season_json": self.season.model_dump(mode="json"),
        }
