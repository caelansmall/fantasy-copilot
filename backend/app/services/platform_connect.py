"""Connect ESPN / Yahoo leagues via PlatformAdapter + stored credentials."""

from __future__ import annotations

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.adapters.espn import EspnAdapter
from app.adapters.yahoo import YahooAdapter
from app.core.crypto import decrypt_json
from app.models.league import League, LeagueConfigVersion
from app.models.platform_credential import PlatformCredential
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


async def connect_espn_league(
    db: AsyncSession,
    user: User,
    external_id_or_url: str,
    *,
    credential_id: UUID,
) -> tuple[League, dict]:
    cred = await db.get(PlatformCredential, credential_id)
    if cred is None or cred.user_id != user.id or cred.platform != "espn":
        raise ValueError("Valid ESPN credential required")
    payload = decrypt_json(cred.encrypted_payload)
    adapter = EspnAdapter(swid=payload["swid"], espn_s2=payload["espn_s2"])
    try:
        return await _sync_via_adapter(
            db, user, platform="espn", external_id=external_id_or_url.strip(), adapter=adapter
        )
    finally:
        await adapter.aclose()


async def connect_yahoo_league(
    db: AsyncSession,
    user: User,
    external_id_or_url: str,
    *,
    credential_id: UUID,
) -> tuple[League, dict]:
    cred = await db.get(PlatformCredential, credential_id)
    if cred is None or cred.user_id != user.id or cred.platform != "yahoo":
        raise ValueError("Valid Yahoo credential required")
    payload = decrypt_json(cred.encrypted_payload)
    token = payload.get("access_token")
    if not token:
        raise ValueError("Yahoo credential missing access_token — reconnect OAuth")
    adapter = YahooAdapter(access_token=token)
    try:
        return await _sync_via_adapter(
            db, user, platform="yahoo", external_id=external_id_or_url.strip(), adapter=adapter
        )
    finally:
        await adapter.aclose()


async def _sync_via_adapter(
    db: AsyncSession,
    user: User,
    *,
    platform: str,
    external_id: str,
    adapter,
) -> tuple[League, dict]:
    league_raw = await adapter.fetch_league(external_id)
    scoring_raw = await adapter.fetch_scoring_settings(external_id)
    scoring = await adapter.normalize_scoring(scoring_raw)
    roster_cfg = await adapter.normalize_roster_config(
        {"roster_positions": league_raw.roster_positions}
    )
    rosters = await adapter.fetch_rosters(external_id)

    waivers = WaiverConfig(type="faab", faab_budget=100)
    keeper = KeeperDynastyConfig(format="redraft")
    season = SeasonConfig(
        teams_in_league=league_raw.total_rosters or max(len(rosters), 1),
        regular_season_weeks=14,
        playoff_start_week=15,
        playoff_teams=4,
        current_season=league_raw.season or 2025,
        current_week=1,
    )
    bundle = LeagueConfigBundle(
        scoring=scoring,
        roster=roster_cfg,
        waivers=waivers,
        keeper_dynasty=keeper,
        season=season,
    )

    existing = await db.scalar(
        select(League).where(League.platform == platform, League.external_id == league_raw.external_id)
    )
    if existing is None:
        league = League(
            platform=platform,
            external_id=league_raw.external_id,
            name=league_raw.name,
            format=keeper.format,
        )
        db.add(league)
        await db.flush()
    else:
        league = existing
        league.name = league_raw.name

    storage = bundle.to_storage_dicts()
    cfg = LeagueConfigVersion(league_id=league.id, **storage)
    db.add(cfg)
    await db.flush()
    league.active_config_version_id = cfg.id

    prior = (
        await db.scalars(select(Team).where(Team.league_id == league.id, Team.user_id == user.id))
    ).all()
    for t in prior:
        t.user_id = None

    claimed: Team | None = None
    named = 0
    for i, roster in enumerate(rosters):
        team = await db.scalar(
            select(Team).where(
                Team.league_id == league.id, Team.external_id == roster.external_id
            )
        )
        display = (roster.metadata or {}).get("name") or f"Team {roster.external_id}"
        if team is None:
            team = Team(
                league_id=league.id,
                external_id=roster.external_id,
                name=str(display),
                user_id=None,
            )
            db.add(team)
            await db.flush()
        else:
            team.name = str(display)
        if claimed is None and i == 0:
            team.user_id = user.id
            claimed = team

        snap = await db.scalar(
            select(Roster).where(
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

        for pid in roster.player_ids:
            player = await _ensure_platform_player(db, platform, pid)
            if not player.full_name.startswith("Player "):
                named += 1
            slot = "BN"
            if pid in roster.starters:
                slot = "FLEX"
            db.add(RosterPlayer(roster_id=snap.id, player_id=player.id, slot=slot))

    await db.commit()
    await db.refresh(league)
    meta = {
        "your_team_id": str(claimed.id) if claimed else None,
        "your_team_name": claimed.name if claimed else None,
        "teams_synced": len(rosters),
        "players_named": named,
        "scoring_label": "Custom",
        "message": f'Synced "{league.name}" from {platform}. Claim your team if needed.',
    }
    return league, meta


async def _ensure_platform_player(db: AsyncSession, platform: str, pid: str) -> Player:
    mapping = await db.scalar(
        select(PlayerPlatformId).where(
            PlayerPlatformId.platform == platform,
            PlayerPlatformId.platform_player_id == pid,
        )
    )
    if mapping:
        player = await db.get(Player, mapping.player_id)
        if player:
            return player
    player = Player(full_name=f"Player {pid}", position="FLEX", status="active")
    db.add(player)
    await db.flush()
    db.add(
        PlayerPlatformId(player_id=player.id, platform=platform, platform_player_id=pid)
    )
    await db.flush()
    return player
