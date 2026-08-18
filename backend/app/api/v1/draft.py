from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, WebSocket, WebSocketDisconnect
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user, get_league_context, require_league_member
from app.core.exceptions import NotFoundError
from app.core.league_context import LeagueContext
from app.core.security import decode_token
from app.db.session import AsyncSessionLocal, get_db
from app.engines.base import RosterPlayerView
from app.engines.draft_assistant import DraftAssistant
from app.models.draft import DraftPick, DraftSession
from app.models.player import Player
from app.models.projection import Projection
from app.models.user import User
from app.scoring.engine import compute_points
from app.services.draft_hub import draft_hub
from app.services.draft_live import (
    build_live_recommendation,
    open_manual_draft_session,
    open_sleeper_draft_session,
    sleeper_poll_loop,
    snapshot_session,
    sync_sleeper_picks_once,
)
from app.services.roster_views import load_team_roster

router = APIRouter(tags=["draft"])


class DraftOpenRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    mode: str = "sleeper"  # sleeper | manual
    draft_id: str | None = None
    type: str = "redraft"


class DraftRecommendRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    team_id: str
    session_id: str | None = None
    recent_pick_positions: list[str] = Field(default_factory=list)
    drafted_player_ids: list[str] = Field(default_factory=list)


@router.post("/leagues/{league_id}/draft/sessions")
async def open_draft_session(
    league_id: str,
    body: DraftOpenRequest,
    user: User = Depends(require_league_member),
    db: AsyncSession = Depends(get_db),
) -> dict:
    _ = user
    try:
        if body.mode == "manual":
            session = await open_manual_draft_session(
                db, league_id=UUID(league_id), draft_type=body.type
            )
        else:
            session = await open_sleeper_draft_session(
                db, league_id=UUID(league_id), draft_id=body.draft_id
            )
            await sync_sleeper_picks_once(db, session)
    except NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=502, detail=f"Draft open failed: {exc}") from exc
    snap = await snapshot_session(db, session.id)
    return snap


@router.get("/leagues/{league_id}/draft/sessions/{session_id}")
async def get_draft_session(
    league_id: str,
    session_id: str,
    _: User = Depends(require_league_member),
    db: AsyncSession = Depends(get_db),
) -> dict:
    try:
        snap = await snapshot_session(db, UUID(session_id))
    except NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    if snap["league_id"] != league_id:
        raise HTTPException(status_code=404, detail="Session not in league")
    return snap


@router.post("/leagues/{league_id}/draft/recommend")
async def draft_recommend(
    league_id: str,
    body: DraftRecommendRequest,
    ctx: LeagueContext = Depends(get_league_context),
    db: AsyncSession = Depends(get_db),
) -> dict:
    if body.session_id:
        try:
            return await build_live_recommendation(
                db,
                ctx,
                league_id=league_id,
                team_id=body.team_id,
                session_id=UUID(body.session_id),
            )
        except NotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    roster, _ = await load_team_roster(db, ctx, league_id, body.team_id)
    drafted = set(body.drafted_player_ids)
    owned = {p.player_id for p in roster.players}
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
        recent_pick_positions=body.recent_pick_positions,
    )
    return {
        "config_version_id": result.config_version_id,
        "summary": result.summary,
        **result.data,
    }


@router.post("/draft/{session_id}/join")
async def join_draft(
    session_id: str,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict:
    _ = user
    session = await db.get(DraftSession, UUID(session_id))
    if session is None:
        raise HTTPException(status_code=404, detail="Session not found")
    return await snapshot_session(db, session.id)


@router.websocket("/draft/{session_id}/ws")
async def draft_ws(websocket: WebSocket, session_id: str) -> None:
    """Live pick stream. Auth via ?token=; optional ?team_id= for pushed recs."""
    token = websocket.query_params.get("token")
    team_id = websocket.query_params.get("team_id")
    if not token:
        await websocket.accept()
        await websocket.close(code=4401)
        return
    try:
        payload = decode_token(token)
        if payload.get("type") != "access":
            await websocket.accept()
            await websocket.close(code=4401)
            return
    except ValueError:
        await websocket.accept()
        await websocket.close(code=4401)
        return

    await draft_hub.connect(session_id, websocket)
    try:
        async with AsyncSessionLocal() as db:
            session = await db.get(DraftSession, UUID(session_id))
            if session is None:
                await websocket.send_json({"type": "error", "detail": "session not found"})
                return
            snap = await snapshot_session(db, session.id)
            await websocket.send_json({"type": "snapshot", "payload": snap})
            if session.platform == "sleeper":
                draft_hub.ensure_poller(
                    session_id,
                    lambda: sleeper_poll_loop(session_id, team_id),
                )

        while True:
            msg = await websocket.receive_json()
            if msg.get("type") == "ping":
                await websocket.send_json({"type": "pong"})
                continue
            if msg.get("type") == "pick":
                async with AsyncSessionLocal() as db:
                    session = await db.get(DraftSession, UUID(session_id))
                    if session is None:
                        await websocket.send_json(
                            {"type": "error", "detail": "session not found"}
                        )
                        continue
                    pick_no = int(msg.get("pick_no") or 0)
                    if pick_no and msg.get("team_id"):
                        existing = await db.scalar(
                            select(DraftPick).where(
                                DraftPick.draft_session_id == session.id,
                                DraftPick.pick_no == pick_no,
                            )
                        )
                        if existing is None:
                            pid = (
                                UUID(msg["player_id"]) if msg.get("player_id") else None
                            )
                            db.add(
                                DraftPick(
                                    draft_session_id=session.id,
                                    pick_no=pick_no,
                                    team_id=UUID(msg["team_id"]),
                                    player_id=pid,
                                )
                            )
                            await db.commit()
                event = {
                    "type": "pick",
                    "player_id": msg.get("player_id"),
                    "position": msg.get("position"),
                    "pick_no": msg.get("pick_no"),
                    "team_id": msg.get("team_id"),
                    "invalidate_pool": True,
                }
                await draft_hub.broadcast(session_id, event)
            elif msg.get("type") == "sync":
                async with AsyncSessionLocal() as db:
                    session = await db.get(DraftSession, UUID(session_id))
                    if session and session.platform == "sleeper":
                        events = await sync_sleeper_picks_once(db, session)
                        for ev in events:
                            await draft_hub.broadcast(session_id, ev)
                        snap = await snapshot_session(db, session.id)
                        await websocket.send_json({"type": "snapshot", "payload": snap})
            elif msg.get("type") == "recommend" and team_id:
                async with AsyncSessionLocal() as db:
                    session = await db.get(DraftSession, UUID(session_id))
                    if session is None:
                        continue
                    ctx = await LeagueContext.load(db, str(session.league_id))
                    rec = await build_live_recommendation(
                        db,
                        ctx,
                        league_id=str(session.league_id),
                        team_id=team_id,
                        session_id=session.id,
                    )
                    await websocket.send_json({"type": "recommendation", "payload": rec})
    except WebSocketDisconnect:
        pass
    finally:
        await draft_hub.disconnect(session_id, websocket)
