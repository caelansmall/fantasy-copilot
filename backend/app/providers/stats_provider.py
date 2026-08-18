from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.projection import PlayerStatLine
from app.schemas.league_config import ScoringConfig
from app.scoring.engine import compute_points


class DbPlayerStatsProvider:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def get_raw_stats(self, player_id: str, week: int, season: int) -> dict[str, float]:
        from uuid import UUID

        row = await self.db.scalar(
            select(PlayerStatLine).where(
                PlayerStatLine.player_id == UUID(player_id),
                PlayerStatLine.week == week,
                PlayerStatLine.season == season,
            )
        )
        if row is None:
            return {}
        return {k: float(v) for k, v in row.raw_stats.items()}


class DbProjectionProvider:
    def __init__(self, db: AsyncSession, scoring: ScoringConfig) -> None:
        self.db = db
        self.scoring = scoring

    async def get_projection_points(
        self, ctx, player_id: str, week: int, season: int
    ) -> float:
        from uuid import UUID

        from app.models.player import Player
        from app.services.heuristic_projections import ensure_projection

        _ = ctx
        player = await self.db.get(Player, UUID(player_id))
        if player is None:
            return 0.0
        row = await ensure_projection(self.db, player, week, season)
        return compute_points(
            {k: float(v) for k, v in row.raw_projection.items()},
            self.scoring,
            position=player.position,
        )


class NullStatsProvider:
    async def get_raw_stats(self, player_id: str, week: int, season: int) -> dict[str, float]:
        _ = player_id, week, season
        return {}


class NullProjectionProvider:
    async def get_projection_points(self, ctx, player_id: str, week: int, season: int) -> float:
        _ = ctx, player_id, week, season
        return 0.0
