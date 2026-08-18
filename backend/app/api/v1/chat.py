from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import require_league_member
from app.chat.orchestrator import handle_chat_message
from app.db.session import get_db
from app.models.chat import ChatMessage
from app.models.user import User

router = APIRouter(tags=["chat"])


class ChatMessageRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    message: str = Field(min_length=1, max_length=4000)
    team_id: str | None = None


@router.post("/chat/{league_id}/message")
async def post_chat_message(
    league_id: str,
    body: ChatMessageRequest,
    user: User = Depends(require_league_member),
    db: AsyncSession = Depends(get_db),
) -> dict:
    try:
        return await handle_chat_message(
            str(user.id),
            league_id,
            body.message,
            db,
            team_id=body.team_id,
        )
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@router.get("/chat/{league_id}/history")
async def chat_history(
    league_id: str,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    user: User = Depends(require_league_member),
    db: AsyncSession = Depends(get_db),
) -> dict:
    rows = (
        await db.scalars(
            select(ChatMessage)
            .where(
                ChatMessage.user_id == user.id,
                ChatMessage.league_id == UUID(league_id),
            )
            .order_by(ChatMessage.created_at.desc())
            .offset(offset)
            .limit(limit)
        )
    ).all()
    messages = [
        {
            "id": str(r.id),
            "role": r.role,
            "content": r.content,
            "tool_calls_json": r.tool_calls_json,
            "created_at": r.created_at.isoformat(),
        }
        for r in reversed(rows)
    ]
    return {"messages": messages}
