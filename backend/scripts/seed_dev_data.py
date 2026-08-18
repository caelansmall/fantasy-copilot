"""Seed sample leagues: Standard, Half-PPR, PPR, Dynasty-Superflex, Guillotine."""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import select

from app.core.security import hash_password
from app.db.session import AsyncSessionLocal
from app.models.league import League, LeagueConfigVersion
from app.models.player import Player
from app.models.projection import Projection
from app.models.roster import Roster, RosterPlayer
from app.models.team import Team
from app.models.user import User
from app.scoring.presets import (
    HALF_PPR_MULTIPLIERS,
    PPR_MULTIPLIERS,
    STANDARD_MULTIPLIERS,
    make_bundle,
)


SAMPLE_PLAYERS = [
    ("Patrick Mahomes", "QB", "KC", 10, {"pass_yd": 280, "pass_td": 2, "int": 0, "rush_yd": 15}),
    ("Josh Allen", "QB", "BUF", 12, {"pass_yd": 260, "pass_td": 2, "int": 1, "rush_yd": 40, "rush_td": 1}),
    ("Christian McCaffrey", "RB", "SF", 9, {"rush_yd": 90, "rush_td": 1, "rec": 5, "rec_yd": 40}),
    ("Breece Hall", "RB", "NYJ", 12, {"rush_yd": 75, "rec": 4, "rec_yd": 30}),
    ("Jahmyr Gibbs", "RB", "DET", 5, {"rush_yd": 70, "rush_td": 1, "rec": 3, "rec_yd": 25}),
    ("CeeDee Lamb", "WR", "DAL", 7, {"rec": 8, "rec_yd": 110, "rec_td": 1}),
    ("Tyreek Hill", "WR", "MIA", 6, {"rec": 7, "rec_yd": 95, "rec_td": 1}),
    ("Amon-Ra St. Brown", "WR", "DET", 5, {"rec": 9, "rec_yd": 85}),
    ("Travis Kelce", "TE", "KC", 10, {"rec": 6, "rec_yd": 70, "rec_td": 1}),
    ("Trey McBride", "TE", "ARI", 11, {"rec": 5, "rec_yd": 55}),
    ("Harrison Butker", "K", "KC", 10, {"xpm": 3, "fgm_30_39": 2}),
    ("San Francisco", "DEF", "SF", 9, {"sack": 3, "def_int": 1, "fum_rec": 0}),
]

# Free agents (not rostered) — used by Waiver Assistant
FREE_AGENTS = [
    ("Jaylen Warren", "RB", "PIT", 5, {"rush_yd": 65, "rec": 3, "rec_yd": 20}),
    ("Rome Odunze", "WR", "CHI", 7, {"rec": 5, "rec_yd": 70, "rec_td": 1}),
    ("Jake Ferguson", "TE", "DAL", 7, {"rec": 4, "rec_yd": 45}),
    ("Jordan Mason", "RB", "SF", 9, {"rush_yd": 55, "rush_td": 1}),
    ("Xavier Worthy", "WR", "KC", 10, {"rec": 4, "rec_yd": 60, "rec_td": 1}),
]

# Opponent roster players — for trade analyzer UI
RIVAL_PLAYERS = [
    ("Saquon Barkley", "RB", "PHI", 5, {"rush_yd": 95, "rush_td": 1, "rec": 2, "rec_yd": 15}),
    ("Ja'Marr Chase", "WR", "CIN", 12, {"rec": 8, "rec_yd": 105, "rec_td": 1}),
    ("Mark Andrews", "TE", "BAL", 14, {"rec": 5, "rec_yd": 60, "rec_td": 1}),
]


async def seed() -> None:
    async with AsyncSessionLocal() as db:
        user = await db.scalar(select(User).where(User.email == "demo@example.com"))
        if user is None:
            # migrate older seed email if present
            legacy = await db.scalar(select(User).where(User.email == "demo@fantasy.local"))
            if legacy is not None:
                legacy.email = "demo@example.com"
                user = legacy
            else:
                user = User(
                    email="demo@example.com",
                    hashed_password=hash_password("password123"),
                    auth_provider="password",
                )
                db.add(user)
            await db.flush()

        formats = [
            ("Standard League", "standard", STANDARD_MULTIPLIERS, "redraft", False),
            ("Half-PPR League", "half_ppr", HALF_PPR_MULTIPLIERS, "redraft", False),
            ("PPR League", "ppr", PPR_MULTIPLIERS, "redraft", False),
            ("Dynasty Superflex", "dynasty_sf", PPR_MULTIPLIERS, "dynasty", True),
            ("Guillotine League", "guillotine", HALF_PPR_MULTIPLIERS, "guillotine", False),
        ]

        players: list[Player] = []
        for name, pos, team, bye, proj in SAMPLE_PLAYERS:
            existing = await db.scalar(select(Player).where(Player.full_name == name))
            if existing:
                players.append(existing)
                continue
            p = Player(full_name=name, position=pos, nfl_team=team, status="active", bye_week=bye)
            db.add(p)
            await db.flush()
            db.add(
                Projection(
                    player_id=p.id,
                    week=1,
                    season=2025,
                    model_version="seed-v1",
                    raw_projection=proj,
                    floor_json={k: v * 0.7 for k, v in proj.items()},
                    ceiling_json={k: v * 1.3 for k, v in proj.items()},
                )
            )
            players.append(p)

        async def upsert_player(name, pos, team, bye, proj) -> Player:
            existing = await db.scalar(select(Player).where(Player.full_name == name))
            if existing:
                has_proj = await db.scalar(
                    select(Projection).where(
                        Projection.player_id == existing.id,
                        Projection.week == 1,
                        Projection.season == 2025,
                    )
                )
                if has_proj is None:
                    db.add(
                        Projection(
                            player_id=existing.id,
                            week=1,
                            season=2025,
                            model_version="seed-v1",
                            raw_projection=proj,
                            floor_json={k: v * 0.7 for k, v in proj.items()},
                            ceiling_json={k: v * 1.3 for k, v in proj.items()},
                        )
                    )
                return existing
            p = Player(full_name=name, position=pos, nfl_team=team, status="active", bye_week=bye)
            db.add(p)
            await db.flush()
            db.add(
                Projection(
                    player_id=p.id,
                    week=1,
                    season=2025,
                    model_version="seed-v1",
                    raw_projection=proj,
                    floor_json={k: v * 0.7 for k, v in proj.items()},
                    ceiling_json={k: v * 1.3 for k, v in proj.items()},
                )
            )
            return p

        for row in FREE_AGENTS:
            await upsert_player(*row)

        rivals: list[Player] = []
        for row in RIVAL_PLAYERS:
            rivals.append(await upsert_player(*row))

        for name, key, multipliers, fmt, superflex in formats:
            external_id = f"seed-{key}"
            league = await db.scalar(
                select(League).where(League.platform == "manual", League.external_id == external_id)
            )
            if league is None:
                bundle = make_bundle(
                    multipliers=multipliers, format_name=fmt, teams=12, superflex=superflex
                )
                league = League(
                    platform="manual",
                    external_id=external_id,
                    name=name,
                    format=fmt,
                )
                db.add(league)
                await db.flush()
                cfg = LeagueConfigVersion(league_id=league.id, **bundle.to_storage_dicts())
                db.add(cfg)
                await db.flush()
                league.active_config_version_id = cfg.id

                team = Team(
                    league_id=league.id,
                    user_id=user.id,
                    external_id="1",
                    name=f"{name} Managers",
                )
                db.add(team)
                await db.flush()
                roster = Roster(team_id=team.id, week=1, season=2025)
                db.add(roster)
                await db.flush()

                slots = ["QB", "RB", "RB", "WR", "WR", "TE", "FLEX", "K", "DEF", "BN", "BN", "BN"]
                for player, slot in zip(players, slots, strict=False):
                    db.add(RosterPlayer(roster_id=roster.id, player_id=player.id, slot=slot))

            rival = await db.scalar(
                select(Team).where(Team.league_id == league.id, Team.external_id == "2")
            )
            if rival is None:
                rival = Team(
                    league_id=league.id,
                    user_id=None,
                    external_id="2",
                    name=f"{name} Rival",
                )
                db.add(rival)
                await db.flush()
                rival_roster = Roster(team_id=rival.id, week=1, season=2025)
                db.add(rival_roster)
                await db.flush()
                for player, slot in zip(rivals, ["RB", "WR", "TE"], strict=False):
                    db.add(
                        RosterPlayer(roster_id=rival_roster.id, player_id=player.id, slot=slot)
                    )

        await db.commit()
        print("Seed complete. Login: demo@example.com / password123")


if __name__ == "__main__":
    asyncio.run(seed())
