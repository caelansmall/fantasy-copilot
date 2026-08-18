from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import DateTime, ForeignKey, String, Text, UniqueConstraint, func
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base


class League(Base):
    __tablename__ = "leagues"
    __table_args__ = (UniqueConstraint("platform", "external_id", name="uq_leagues_platform_ext"),)

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    platform: Mapped[str] = mapped_column(String(32), nullable=False)
    external_id: Mapped[str] = mapped_column(Text, nullable=False)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    format: Mapped[str] = mapped_column(String(32), nullable=False)
    active_config_version_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("league_config_versions.id", use_alter=True, name="fk_active_config"),
        nullable=True,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    config_versions = relationship(
        "LeagueConfigVersion",
        back_populates="league",
        foreign_keys="LeagueConfigVersion.league_id",
    )
    active_config = relationship(
        "LeagueConfigVersion",
        foreign_keys=[active_config_version_id],
        post_update=True,
    )
    teams = relationship("Team", back_populates="league")


class LeagueConfigVersion(Base):
    __tablename__ = "league_config_versions"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    league_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("leagues.id"), nullable=False
    )
    scoring_json: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    roster_json: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    waivers_json: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    keeper_dynasty_json: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    season_json: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    effective_from: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    league = relationship("League", back_populates="config_versions", foreign_keys=[league_id])
