"""Position-based weekly projection fallback when no model row exists."""

from __future__ import annotations

import hashlib
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.player import Player
from app.models.projection import Projection
from app.scoring.engine import TYPICAL_RAW_STATS

MODEL_VERSION = "heuristic-v3"
_STALE_HEURISTICS = {"heuristic-v1", "heuristic-v2"}

# Typical weekly raw-stat shapes (canonical keys used by the scoring engine)
_BASE_STATS: dict[str, dict[str, float]] = TYPICAL_RAW_STATS


def _jitter(name: str, position: str) -> float:
    digest = hashlib.sha256(f"{name}|{position}".encode()).hexdigest()
    return 0.92 + (int(digest[:4], 16) / 65535) * 0.16


def rank_factor(search_rank: int | None, position: str | None = None) -> float:
    """Scale typical-starter production by Sleeper search rank (lower is better)."""
    pos = (position or "").upper()
    if pos in ("DST", "D/ST", "D"):
        pos = "DEF"
    # Team DST / kickers are ranked hundreds of spots below skill players on Sleeper.
    # Do not treat that as "replacement-level fantasy production."
    if pos in ("K", "DEF"):
        if search_rank is None or search_rank > 120:
            return 1.08
        if search_rank <= 16:
            return 1.38
        if search_rank <= 40:
            return 1.22
        return 1.10
    if search_rank is None:
        return 1.0
    r = max(1, int(search_rank))
    if r <= 8:
        return 1.50
    if r <= 24:
        return 1.32
    if r <= 48:
        return 1.15
    if r <= 80:
        return 1.00
    if r <= 120:
        return 0.85
    if r <= 180:
        return 0.70
    if r <= 250:
        return 0.58
    return 0.48


def heuristic_raw_stats(player: Player) -> dict[str, float]:
    pos = (player.position or "FLEX").upper()
    if pos in ("DST", "D/ST", "DEF"):
        pos = "DEF"
    base = dict(_BASE_STATS.get(pos) or _BASE_STATS["WR"])
    factor = _jitter(player.full_name, pos) * rank_factor(
        getattr(player, "search_rank", None), pos
    )
    if player.status and player.status.lower() not in ("active", "healthy"):
        factor *= 0.55
    stats = {k: round(v * factor, 2) for k, v in base.items()}
    if pos == "TE" and "rec" in stats:
        stats["bonus_rec_te"] = stats["rec"]
    return stats


async def latest_projection(
    db: AsyncSession, player_id: UUID, week: int, season: int
) -> Projection | None:
    exact = await db.scalar(
        select(Projection)
        .where(
            Projection.player_id == player_id,
            Projection.week == week,
            Projection.season == season,
        )
        .order_by(Projection.generated_at.desc())
    )
    if exact is not None:
        return exact
    return await db.scalar(
        select(Projection)
        .where(Projection.player_id == player_id)
        .order_by(Projection.generated_at.desc())
    )


def _is_stale_heuristic(row: Projection) -> bool:
    return row.model_version in _STALE_HEURISTICS or (
        row.model_version.startswith("heuristic") and row.model_version != MODEL_VERSION
    )


async def ensure_projection(
    db: AsyncSession,
    player: Player,
    week: int,
    season: int,
) -> Projection:
    existing = await latest_projection(db, player.id, week, season)
    if (
        existing is not None
        and existing.week == week
        and existing.season == season
        and not _is_stale_heuristic(existing)
    ):
        return existing

    raw = heuristic_raw_stats(player)
    floor = {k: round(v * 0.65, 2) for k, v in raw.items()}
    ceiling = {k: round(v * 1.4, 2) for k, v in raw.items()}

    if existing is not None and existing.week == week and existing.season == season:
        existing.model_version = MODEL_VERSION
        existing.raw_projection = raw
        existing.floor_json = floor
        existing.ceiling_json = ceiling
        await db.flush()
        return existing

    row = Projection(
        player_id=player.id,
        week=week,
        season=season,
        model_version=MODEL_VERSION,
        raw_projection=raw,
        floor_json=floor,
        ceiling_json=ceiling,
    )
    db.add(row)
    await db.flush()
    return row
