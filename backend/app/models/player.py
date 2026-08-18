from __future__ import annotations

import uuid
from datetime import date, datetime

from sqlalchemy import Date, DateTime, ForeignKey, Integer, String, Text, func
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base


class Player(Base):
    __tablename__ = "players"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    full_name: Mapped[str] = mapped_column(Text, nullable=False)
    position: Mapped[str] = mapped_column(String(16), nullable=False)
    nfl_team: Mapped[str | None] = mapped_column(String(8), nullable=True)
    status: Mapped[str | None] = mapped_column(String(32), nullable=True)
    birthdate: Mapped[date | None] = mapped_column(Date, nullable=True)
    draft_year: Mapped[int | None] = mapped_column(Integer, nullable=True)
    bye_week: Mapped[int | None] = mapped_column(Integer, nullable=True)
    search_rank: Mapped[int | None] = mapped_column(Integer, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )

    platform_ids = relationship("PlayerPlatformId", back_populates="player")


class PlayerPlatformId(Base):
    __tablename__ = "player_platform_ids"

    player_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("players.id"), nullable=False
    )
    platform: Mapped[str] = mapped_column(String(32), primary_key=True)
    platform_player_id: Mapped[str] = mapped_column(Text, primary_key=True)

    player = relationship("Player", back_populates="platform_ids")
