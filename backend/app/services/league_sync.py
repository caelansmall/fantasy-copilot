from __future__ import annotations

import logging
import re
from datetime import date
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.adapters.sleeper import SleeperAdapter
from app.core.exceptions import NotFoundError
from app.models.league import League, LeagueConfigVersion
from app.models.player import Player, PlayerPlatformId
from app.models.roster import Roster, RosterPlayer
from app.models.team import Team
from app.models.user import User
from app.schemas.league_config import (
    KeeperDynastyConfig,
    LeagueConfigBundle,
    SeasonConfig,
    WaiverConfig,
)

logger = logging.getLogger(__name__)


def parse_sleeper_external_id(external_id_or_url: str) -> str:
    text = external_id_or_url.strip()
    match = re.search(r"sleeper\.app/(?:leagues?|draft)/([A-Za-z0-9]+)", text)
    if match:
        return match.group(1)
    if re.fullmatch(r"[A-Za-z0-9]+", text):
        return text
    raise ValueError("Could not parse Sleeper league id from input")


async def connect_sleeper_league(
    db: AsyncSession,
    user: User,
    external_id_or_url: str,
    *,
    sleeper_username: str | None = None,
    adapter: SleeperAdapter | None = None,
) -> tuple[League, dict]:
    """
    Sync a Sleeper league and claim a team for the connecting user.

    Returns (league, sync_meta) where sync_meta explains what happened for the UI.
    """
    external_id = parse_sleeper_external_id(external_id_or_url)
    owns_adapter = adapter is None
    adapter = adapter or SleeperAdapter()
    try:
        existing = await db.scalar(
            select(League).where(League.platform == "sleeper", League.external_id == external_id)
        )
        league_raw = await adapter.fetch_league(external_id)
        users = await adapter.fetch_users(external_id)
        rosters = await adapter.fetch_rosters(external_id)
        scoring = await adapter.normalize_scoring(league_raw.scoring_settings)
        roster_cfg = await adapter.normalize_roster_config(
            {"roster_positions": league_raw.roster_positions}
        )

        # Resolve real NFL player names once for all rostered IDs
        needed_ids: set[str] = set()
        for roster in rosters:
            needed_ids.update(roster.player_ids)
        players_dict = await adapter.fetch_nfl_players() if needed_ids else {}

        settings = league_raw.settings or {}
        waiver_type = "faab" if settings.get("disable_adds") != 1 else "none"
        waivers = WaiverConfig(
            type=waiver_type if waiver_type != "none" else "rolling",
            faab_budget=int(settings.get("waiver_budget", 100) or 100),
        )
        sleeper_type = int(settings.get("type") or 0)
        if sleeper_type == 2:
            fmt = "dynasty"
        elif sleeper_type == 1:
            fmt = "keeper"
        else:
            fmt = "redraft"
        taxi = int(settings.get("taxi_slots") or 0) > 0
        keepers = int(settings.get("max_keepers") or 0) if fmt in ("keeper", "dynasty") else None
        rookie_rounds = int(settings.get("draft_rounds") or 3) if fmt == "dynasty" else None
        keeper = KeeperDynastyConfig(
            format=fmt,  # type: ignore[arg-type]
            keeper_count=keepers,
            rookie_draft_rounds=rookie_rounds,
            taxi_squad=taxi if fmt == "dynasty" else False,
            elimination_enabled=fmt == "guillotine",
            prefer_floor_waivers=fmt == "guillotine",
            weeks_until_next_cut=1 if fmt == "guillotine" else None,
        )
        season = SeasonConfig(
            teams_in_league=league_raw.total_rosters or max(len(rosters), 1),
            regular_season_weeks=int(settings.get("playoff_week_start", 15) or 15) - 1,
            playoff_start_week=int(settings.get("playoff_week_start", 15) or 15),
            playoff_teams=int(settings.get("playoff_teams", 4) or 4),
            current_season=league_raw.season or 2025,
            current_week=int(settings.get("leg", 1) or 1),
        )
        bundle = LeagueConfigBundle(
            scoring=scoring,
            roster=roster_cfg,
            waivers=waivers,
            keeper_dynasty=keeper,
            season=season,
        )

        if existing is None:
            league = League(
                platform="sleeper",
                external_id=external_id,
                name=league_raw.name,
                format=keeper.format,
            )
            db.add(league)
            await db.flush()
        else:
            league = existing
            league.name = league_raw.name
            league.format = keeper.format

        storage = bundle.to_storage_dicts()
        cfg = LeagueConfigVersion(league_id=league.id, **storage)
        db.add(cfg)
        await db.flush()
        league.active_config_version_id = cfg.id

        user_map = {u.get("user_id"): u for u in users}
        username_norm = (sleeper_username or "").strip().lstrip("@").lower()
        matched_owner_id: str | None = None
        if username_norm:
            for u in users:
                uname = str(u.get("username") or "").lower()
                dname = str(u.get("display_name") or "").lower()
                if username_norm in {uname, dname}:
                    matched_owner_id = str(u.get("user_id"))
                    break

        # Clear previous ownership in this league for this app user (re-claim cleanly)
        prior = (
            await db.scalars(select(Team).where(Team.league_id == league.id, Team.user_id == user.id))
        ).all()
        for t in prior:
            t.user_id = None

        claimed: Team | None = None
        players_resolved = 0
        players_stubbed = 0

        for roster in rosters:
            team = await db.scalar(
                select(Team).where(
                    Team.league_id == league.id, Team.external_id == roster.external_id
                )
            )
            owner = user_map.get(roster.owner_external_id or "")
            display = (
                (owner or {}).get("display_name")
                or (owner or {}).get("username")
                or f"Team {roster.external_id}"
            )
            if team is None:
                team = Team(
                    league_id=league.id,
                    external_id=roster.external_id,
                    name=display,
                    user_id=None,
                )
                db.add(team)
                await db.flush()
            else:
                team.name = display

            if matched_owner_id and roster.owner_external_id == matched_owner_id:
                team.user_id = user.id
                claimed = team

            snap = await db.scalar(
                select(Roster)
                .options(selectinload(Roster.players))
                .where(
                    Roster.team_id == team.id,
                    Roster.week == season.current_week,
                    Roster.season == season.current_season,
                )
            )
            if snap is None:
                snap = Roster(
                    team_id=team.id,
                    week=season.current_week,
                    season=season.current_season,
                )
                db.add(snap)
                await db.flush()
            else:
                for rp in list(snap.players):
                    await db.delete(rp)
                await db.flush()

            # Map starters to concrete slot labels from league roster_positions order
            starter_slots = [
                p
                for p in league_raw.roster_positions
                if p not in ("BN", "BENCH", "IR", "RESERVE", "TAXI")
            ]
            starter_slot_by_pid: dict[str, str] = {}
            for idx, pid in enumerate(roster.starters):
                if idx < len(starter_slots):
                    starter_slot_by_pid[pid] = starter_slots[idx]

            for pid in roster.player_ids:
                player, resolved = await _ensure_player(
                    db, pid, players_dict.get(pid)
                )
                if resolved:
                    players_resolved += 1
                else:
                    players_stubbed += 1
                if pid in starter_slot_by_pid:
                    slot = starter_slot_by_pid[pid]
                elif pid in roster.reserve:
                    slot = "IR"
                elif pid in roster.taxi:
                    slot = "TAXI"
                else:
                    slot = "BN"
                db.add(RosterPlayer(roster_id=snap.id, player_id=player.id, slot=slot))

        if claimed is None:
            # Fallback: first unowned team — UI should prompt user to pick their team
            any_team = await db.scalar(
                select(Team).where(Team.league_id == league.id).order_by(Team.name)
            )
            if any_team is None:
                raise NotFoundError("No rosters found for league")
            any_team.user_id = user.id
            claimed = any_team

        await db.commit()
        await db.refresh(league)

        scoring_label = _scoring_label(scoring.multipliers.get("rec"))
        meta = {
            "your_team_id": str(claimed.id) if claimed else None,
            "your_team_name": claimed.name if claimed else None,
            "teams_synced": len(rosters),
            "players_on_rosters": len(needed_ids),
            "players_named": players_resolved,
            "players_unnamed": players_stubbed,
            "matched_by_username": bool(matched_owner_id),
            "sleeper_username": sleeper_username,
            "scoring_label": scoring_label,
            "week": season.current_week,
            "season": season.current_season,
            "message": _sync_message(
                league_name=league.name,
                team_name=claimed.name if claimed else "your team",
                named=players_resolved,
                total=len(needed_ids),
                matched=bool(matched_owner_id),
                username=sleeper_username,
            ),
        }
        return league, meta
    finally:
        if owns_adapter:
            await adapter.aclose()


def _scoring_label(rec: float | None) -> str:
    if rec is None:
        return "custom"
    if rec == 0:
        return "Standard"
    if rec == 0.5:
        return "Half-PPR"
    if rec == 1.0:
        return "PPR"
    return f"{rec} PPR"


def _sync_message(
    *,
    league_name: str,
    team_name: str,
    named: int,
    total: int,
    matched: bool,
    username: str | None,
) -> str:
    claim = (
        f"Linked to {team_name} via @{username}."
        if matched and username
        else f"Linked to {team_name}. If that’s not you, pick your team on the league page."
    )
    return (
        f'Synced "{league_name}": {named}/{total or named} players named. {claim}'
    )


async def claim_team(
    db: AsyncSession,
    *,
    league_id: UUID,
    team_id: UUID,
    user: User,
) -> Team:
    team = await db.get(Team, team_id)
    if team is None or team.league_id != league_id:
        raise NotFoundError("Team not found in league")
    others = (
        await db.scalars(select(Team).where(Team.league_id == league_id, Team.user_id == user.id))
    ).all()
    for t in others:
        t.user_id = None
    team.user_id = user.id
    await db.commit()
    await db.refresh(team)
    return team


async def _ensure_player(
    db: AsyncSession,
    sleeper_player_id: str,
    meta: dict | None,
) -> tuple[Player, bool]:
    """Upsert canonical player from Sleeper meta. Returns (player, named_from_meta)."""
    mapping = await db.scalar(
        select(PlayerPlatformId).where(
            PlayerPlatformId.platform == "sleeper",
            PlayerPlatformId.platform_player_id == sleeper_player_id,
        )
    )
    named = False
    full_name = f"Player {sleeper_player_id}"
    position = "FLEX"
    nfl_team = None
    status = "active"
    bye_week = None
    birthdate = None
    search_rank = None

    if meta:
        full_name = str(meta.get("full_name") or full_name)
        position = str(meta.get("position") or position)
        nfl_team = meta.get("team")
        inj = meta.get("injury_status")
        raw_status = meta.get("status") or "Active"
        status = str(inj or raw_status).lower().replace(" ", "_")
        bye = meta.get("bye_week")
        if isinstance(bye, int):
            bye_week = bye
        elif isinstance(bye, str) and bye.isdigit():
            bye_week = int(bye)
        bd = meta.get("birth_date")
        if isinstance(bd, str) and len(bd) >= 8:
            try:
                birthdate = date.fromisoformat(bd[:10])
            except ValueError:
                birthdate = None
        named = not full_name.startswith("Player ")
        raw_rank = meta.get("search_rank")
        if isinstance(raw_rank, int):
            search_rank = raw_rank
        elif isinstance(raw_rank, str) and raw_rank.isdigit():
            search_rank = int(raw_rank)

    if mapping:
        player = await db.get(Player, mapping.player_id)
        if player:
            # Upgrade stubs / refresh metadata
            if named or player.full_name.startswith("Player "):
                player.full_name = full_name
            player.position = position or player.position
            if nfl_team:
                player.nfl_team = str(nfl_team)
            if status:
                player.status = status
            if bye_week is not None:
                player.bye_week = bye_week
            if birthdate is not None:
                player.birthdate = birthdate
            if search_rank is not None:
                player.search_rank = search_rank
            await db.flush()
            return player, named or not player.full_name.startswith("Player ")

    player = Player(
        full_name=full_name,
        position=position,
        nfl_team=str(nfl_team) if nfl_team else None,
        status=status,
        bye_week=bye_week,
        birthdate=birthdate,
        search_rank=search_rank,
    )
    db.add(player)
    await db.flush()
    db.add(
        PlayerPlatformId(
            player_id=player.id,
            platform="sleeper",
            platform_player_id=sleeper_player_id,
        )
    )
    await db.flush()
    return player, named


async def get_team_roster_view(
    db: AsyncSession,
    league_id: UUID,
    team_id: UUID,
    *,
    week: int | None = None,
    season: int | None = None,
) -> tuple[Roster, list[tuple[RosterPlayer, Player]], LeagueConfigVersion]:
    league = await db.get(League, league_id)
    if league is None or league.active_config_version_id is None:
        raise NotFoundError("League not found")
    cfg = await db.get(LeagueConfigVersion, league.active_config_version_id)
    if cfg is None:
        raise NotFoundError("Config not found")

    q = select(Roster).where(Roster.team_id == team_id)
    if week is not None:
        q = q.where(Roster.week == week)
    if season is not None:
        q = q.where(Roster.season == season)
    q = q.order_by(Roster.captured_at.desc())
    roster = await db.scalar(q)
    if roster is None:
        raise NotFoundError("Roster not found")

    rows = (
        await db.execute(
            select(RosterPlayer, Player)
            .join(Player, Player.id == RosterPlayer.player_id)
            .where(RosterPlayer.roster_id == roster.id)
        )
    ).all()
    return roster, list(rows), cfg
