from __future__ import annotations

from uuid import UUID, uuid4

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import require_league_member
from app.db.session import get_db
from app.models.platform_credential import RecommendationSignal
from app.models.user import User

router = APIRouter(tags=["signals"])


class SignalRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    engine: str = Field(min_length=1, max_length=64)
    accepted: bool
    payload: dict = Field(default_factory=dict)


@router.post("/leagues/{league_id}/signals")
async def log_recommendation_signal(
    league_id: str,
    body: SignalRequest,
    user: User = Depends(require_league_member),
    db: AsyncSession = Depends(get_db),
) -> dict:
    row = RecommendationSignal(
        id=uuid4(),
        user_id=user.id,
        league_id=UUID(league_id),
        engine=body.engine,
        accepted=body.accepted,
        payload_json=body.payload,
    )
    db.add(row)
    await db.commit()
    return {"id": str(row.id), "logged": True}
