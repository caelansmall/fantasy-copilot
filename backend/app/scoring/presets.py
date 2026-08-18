from __future__ import annotations

from app.schemas.league_config import (
    CustomScoringRule,
    KeeperDynastyConfig,
    LeagueConfigBundle,
    RosterConfig,
    ScoringConfig,
    SeasonConfig,
    WaiverConfig,
)

STANDARD_MULTIPLIERS = {
    "pass_yd": 0.04,
    "pass_td": 4.0,
    "int": -2.0,
    "rush_yd": 0.1,
    "rush_td": 6.0,
    "rec": 0.0,
    "rec_yd": 0.1,
    "rec_td": 6.0,
    "fum_lost": -2.0,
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
}

PPR_MULTIPLIERS = {**STANDARD_MULTIPLIERS, "rec": 1.0}
HALF_PPR_MULTIPLIERS = {**STANDARD_MULTIPLIERS, "rec": 0.5}
TE_PREMIUM_PPR_MULTIPLIERS = {**PPR_MULTIPLIERS, "bonus_rec_te": 1.0}


def default_roster(superflex: bool = False) -> RosterConfig:
    slots = {"QB": 1, "RB": 2, "WR": 2, "TE": 1, "FLEX": 1, "K": 1, "DEF": 1}
    if superflex:
        slots = {"QB": 1, "RB": 2, "WR": 2, "TE": 1, "FLEX": 1, "SUPERFLEX": 1, "K": 0, "DEF": 0}
        # remove zero slots
        slots = {k: v for k, v in slots.items() if v > 0}
    return RosterConfig(
        starting_slots=slots,
        bench_size=6,
        ir_spots=1,
        taxi_spots=0,
        flex_eligible=["RB", "WR", "TE"],
        superflex_eligible=["QB", "RB", "WR", "TE"],
        total_roster_size=sum(slots.values()) + 6 + 1,
    )


def make_bundle(
    *,
    multipliers: dict[str, float],
    format_name: str = "redraft",
    teams: int = 12,
    superflex: bool = False,
    custom_rules: list[CustomScoringRule] | None = None,
) -> LeagueConfigBundle:
    keeper = KeeperDynastyConfig(format=format_name)  # type: ignore[arg-type]
    if format_name in ("keeper", "dynasty"):
        keeper = KeeperDynastyConfig(
            format=format_name,  # type: ignore[arg-type]
            keeper_count=3 if format_name == "keeper" else 0,
            rookie_draft_rounds=4 if format_name == "dynasty" else None,
            taxi_squad=format_name == "dynasty",
        )
    elif format_name == "guillotine":
        keeper = KeeperDynastyConfig(
            format="guillotine",
            elimination_enabled=True,
            teams_eliminated_per_period=1,
            weeks_until_next_cut=1,
            prefer_floor_waivers=True,
        )
    return LeagueConfigBundle(
        scoring=ScoringConfig(multipliers=multipliers, custom_rules=custom_rules or []),
        roster=default_roster(superflex=superflex),
        waivers=WaiverConfig(type="faab", faab_budget=100),
        keeper_dynasty=keeper,
        season=SeasonConfig(
            teams_in_league=teams,
            regular_season_weeks=14,
            playoff_start_week=15,
            playoff_teams=4,
            current_season=2025,
            current_week=1,
        ),
    )
