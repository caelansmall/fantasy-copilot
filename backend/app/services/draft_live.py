"""Live Sleeper draft sync: poll picks → DB → WebSocket fan-out."""

from __future__ import annotations

import asyncio
import logging
from datetime import UTC, datetime
from uuid import UUID, uuid4

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.adapters.sleeper import SleeperAdapter
from app.core.exceptions import NotFoundError
from app.core.league_context import LeagueContext
from app.db.session import AsyncSessionLocal
from app.engines.base import RosterPlayerView
from app.engines.draft_assistant import DraftAssistant
from app.models.draft import DraftPick, DraftSession
from app.models.league import League
from app.models.player import Player, PlayerPlatformId
from app.models.projection import Projection
from app.models.team import Team
from app.scoring.engine import compute_points
from app.services.draft_hub import draft_hub
from app.services.roster_views import load_team_roster

logger = logging.getLogger(__name__)


async def open_sleeper_draft_session(
    db: AsyncSession,
    *,
    league_id: UUID,
    draft_id: str | None = None,
) -> DraftSession:
    league = await db.get(League, league_id)
    if league is None or league.platform != "sleeper":
        raise NotFoundError("Sleeper league required for live draft")

    adapter = SleeperAdapter()
    try:
        if not draft_id:
            drafts = await adapter.fetch_league_drafts(league.external_id)
            if not drafts:
                raise NotFoundError("No drafts found for this Sleeper league")
            # Prefer pre_draft / drafting, else latest
            active = [
                d
                for d in drafts
                if str(d.get("status") or "") in ("pre_draft", "drafting")
            ]
            chosen = active[0] if active else drafts[0]
            draft_id = str(chosen.get("draft_id"))
        draft_meta = await adapter.fetch_draft(draft_id)
    finally:
        await adapter.aclose()

    existing = await db.scalar(
        select(DraftSession).where(
            DraftSession.league_id == league_id,
            DraftSession.platform == "sleeper",
            DraftSession.external_draft_id == draft_id,
        )
    )
    if existing:
        existing.state = str(draft_meta.get("status") or existing.state)
        existing.meta_json = {**(existing.meta_json or {}), "sleeper": draft_meta}
        await db.commit()
        await db.refresh(existing)
        return existing

    session = DraftSession(
        id=uuid4(),
        league_id=league_id,
        type=str(draft_meta.get("type") or "redraft"),
        state=str(draft_meta.get("status") or "active"),
        platform="sleeper",
        external_draft_id=draft_id,
        meta_json={"sleeper": draft_meta},
        started_at=datetime.now(tz=UTC),
    )
    db.add(session)
    await db.commit()
    await db.refresh(session)
    return session


async def open_manual_draft_session(
    db: AsyncSession,
    *,
    league_id: UUID,
    draft_type: str = "redraft",
) -> DraftSession:
    session = DraftSession(
        id=uuid4(),
        league_id=league_id,
        type=draft_type,
        state="active",
        platform="manual",
        external_draft_id=None,
        meta_json={},
        started_at=datetime.now(tz=UTC),
    )
    db.add(session)
    await db.commit()
    await db.refresh(session)
    return session


async def snapshot_session(db: AsyncSession, session_id: UUID) -> dict:
    session = await db.scalar(
        select(DraftSession)
        .options(selectinload(DraftSession.picks))
        .where(DraftSession.id == session_id)
    )
    if session is None:
        raise NotFoundError("Draft session not found")
    picks = sorted(session.picks, key=lambda p: p.pick_no)
    player_ids = [p.player_id for p in picks if p.player_id]
    players = {}
    if player_ids:
        rows = (await db.scalars(select(Player).where(Player.id.in_(player_ids)))).all()
        players = {p.id: p for p in rows}
    teams = {
        t.id: t
        for t in (
            await db.scalars(select(Team).where(Team.league_id == session.league_id))
        ).all()
    }
    pick_rows = []
    for p in picks:
        pl = players.get(p.player_id) if p.player_id else None
        team = teams.get(p.team_id)
        pick_rows.append(
            {
                "pick_no": p.pick_no,
                "team_id": str(p.team_id),
                "team_name": team.name if team else None,
                "player_id": str(p.player_id) if p.player_id else None,
                "player_name": pl.full_name if pl else None,
                "position": pl.position if pl else None,
            }
        )
    return {
        "session_id": str(session.id),
        "league_id": str(session.league_id),
        "platform": session.platform,
        "external_draft_id": session.external_draft_id,
        "state": session.state,
        "type": session.type,
        "picks": pick_rows,
        "ws_path": f"/api/v1/draft/{session.id}/ws",
    }


async def sync_sleeper_picks_once(db: AsyncSession, session: DraftSession) -> list[dict]:
    if session.platform != "sleeper" or not session.external_draft_id:
        return []
    adapter = SleeperAdapter()
    try:
        raw_picks = await adapter.fetch_draft_picks(session.external_draft_id)
        draft_meta = await adapter.fetch_draft(session.external_draft_id)
    finally:
        await adapter.aclose()

    session.state = str(draft_meta.get("status") or session.state)
    session.meta_json = {**(session.meta_json or {}), "sleeper": draft_meta}

    teams = (
        await db.scalars(select(Team).where(Team.league_id == session.league_id))
    ).all()
    team_by_roster = {t.external_id: t for t in teams}

    existing_nos = {
        p.pick_no
        for p in (
            await db.scalars(
                select(DraftPick).where(DraftPick.draft_session_id == session.id)
            )
        ).all()
    }

    new_events: list[dict] = []
    for row in raw_picks:
        pick_no = int(row.get("pick_no") or 0)
        if not pick_no or pick_no in existing_nos:
            continue
        roster_id = str(row.get("roster_id") or "")
        team = team_by_roster.get(roster_id)
        if team is None:
            # Sleeper sometimes uses draft_slot; fall back to first team
            team = teams[0] if teams else None
        if team is None:
            continue
        sleeper_pid = str(row.get("player_id") or "")
        player = await _resolve_sleeper_player(db, sleeper_pid) if sleeper_pid else None
        db.add(
            DraftPick(
                draft_session_id=session.id,
                pick_no=pick_no,
                team_id=team.id,
                player_id=player.id if player else None,
                picked_at=datetime.now(tz=UTC),
            )
        )
        existing_nos.add(pick_no)
        new_events.append(
            {
                "type": "pick",
                "pick_no": pick_no,
                "team_id": str(team.id),
                "team_name": team.name,
                "player_id": str(player.id) if player else None,
                "player_name": player.full_name if player else f"Player {sleeper_pid}",
                "position": player.position if player else None,
                "sleeper_player_id": sleeper_pid,
                "invalidate_pool": True,
            }
        )
    await db.commit()
    return new_events


async def _resolve_sleeper_player(db: AsyncSession, sleeper_pid: str) -> Player | None:
    mapping = await db.scalar(
        select(PlayerPlatformId).where(
            PlayerPlatformId.platform == "sleeper",
            PlayerPlatformId.platform_player_id == sleeper_pid,
        )
    )
    if mapping:
        return await db.get(Player, mapping.player_id)

    # Lazy resolve from NFL directory
    adapter = SleeperAdapter()
    try:
        players = await adapter.fetch_nfl_players()
    finally:
        await adapter.aclose()
    meta = players.get(sleeper_pid)
    if not meta:
        return None
    player = Player(
        full_name=str(meta.get("full_name") or f"Player {sleeper_pid}"),
        position=str(meta.get("position") or "FLEX"),
        nfl_team=str(meta["team"]) if meta.get("team") else None,
        status=str(meta.get("status") or "active").lower().replace(" ", "_"),
    )
    db.add(player)
    await db.flush()
    db.add(
        PlayerPlatformId(
            player_id=player.id,
            platform="sleeper",
            platform_player_id=sleeper_pid,
        )
    )
    await db.flush()
    return player


async def build_live_recommendation(
    db: AsyncSession,
    ctx: LeagueContext,
    *,
    league_id: str,
    team_id: str,
    session_id: UUID,
) -> dict:
    picks = (
        await db.scalars(
            select(DraftPick).where(DraftPick.draft_session_id == session_id)
        )
    ).all()
    drafted = {str(p.player_id) for p in picks if p.player_id}
    recent_positions: list[str] = []
    for p in sorted(picks, key=lambda x: x.pick_no)[-8:]:
        if p.player_id:
            pl = await db.get(Player, p.player_id)
            if pl:
                recent_positions.append(pl.position)

    roster, _ = await load_team_roster(db, ctx, league_id, team_id)
    owned = {p.player_id for p in roster.players}
    # During live draft, treat already-drafted-to-this-team as owned
    for p in picks:
        if p.player_id and str(p.team_id) == team_id:
            owned.add(str(p.player_id))

    proj_rows = (
        await db.scalars(
            select(Projection).where(
                Projection.week == ctx.season.current_week,
                Projection.season == ctx.season.current_season,
            )
        )
    ).all()
    available: list[RosterPlayerView] = []
    seen: set[str] = set()
    for proj in proj_rows:
        pid = str(proj.player_id)
        if pid in drafted or pid in owned or pid in seen:
            continue
        seen.add(pid)
        player = await db.get(Player, proj.player_id)
        if player is None:
            continue
        pts = compute_points(
            {k: float(v) for k, v in proj.raw_projection.items()},
            ctx.scoring,
            position=player.position,
        )
        available.append(
            RosterPlayerView(
                player_id=pid,
                full_name=player.full_name,
                position=player.position,
                slot="FA",
                status=player.status,
                projected_points=pts,
            )
        )
    result = await DraftAssistant().recommend(
        ctx,
        available=available,
        roster=roster,
        recent_pick_positions=recent_positions,
    )
    return {
        "config_version_id": result.config_version_id,
        "summary": result.summary,
        **result.data,
        "recent_pick_positions": recent_positions,
        "drafted_count": len(drafted),
    }


async def sleeper_poll_loop(session_id: str, team_id: str | None = None) -> None:
    """Poll Sleeper while WS clients are connected; broadcast new picks + recs."""
    sid = UUID(session_id)
    while draft_hub.room_size(session_id) > 0:
        try:
            async with AsyncSessionLocal() as db:
                session = await db.get(DraftSession, sid)
                if session is None:
                    break
                events = await sync_sleeper_picks_once(db, session)
                for ev in events:
                    await draft_hub.broadcast(session_id, ev)
                if events and team_id:
                    from app.core.league_context import LeagueContext

                    try:
                        ctx = await LeagueContext.load(db, str(session.league_id))
                        rec = await build_live_recommendation(
                            db,
                            ctx,
                            league_id=str(session.league_id),
                            team_id=team_id,
                            session_id=sid,
                        )
                        await draft_hub.broadcast(
                            session_id,
                            {"type": "recommendation", "payload": rec},
                        )
                    except Exception:  # noqa: BLE001
                        logger.exception("Failed to push live recommendation")
                await draft_hub.broadcast(
                    session_id,
                    {
                        "type": "heartbeat",
                        "state": session.state,
                        "pick_count": len(
                            (
                                await db.scalars(
                                    select(DraftPick).where(
                                        DraftPick.draft_session_id == sid
                                    )
                                )
                            ).all()
                        ),
                    },
                )
        except Exception:  # noqa: BLE001
            logger.exception("Sleeper draft poll error")
        await asyncio.sleep(2.0)
