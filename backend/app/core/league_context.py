from __future__ import annotations

import json
import logging
from dataclasses import asdict, dataclass
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.core.exceptions import NotFoundError
from app.models.league import League, LeagueConfigVersion
from app.schemas.league_config import (
    KeeperDynastyConfig,
    LeagueConfigBundle,
    RosterConfig,
    ScoringConfig,
    SeasonConfig,
    WaiverConfig,
)

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class LeagueContext:
    league_id: str
    config_version_id: str
    scoring: ScoringConfig
    roster: RosterConfig
    waivers: WaiverConfig
    keeper_dynasty: KeeperDynastyConfig
    season: SeasonConfig

    @classmethod
    async def load(cls, db: AsyncSession, league_id: str) -> LeagueContext:
        league_uuid = UUID(league_id) if not isinstance(league_id, UUID) else league_id

        league = await db.get(League, league_uuid)
        if league is None or league.active_config_version_id is None:
            raise NotFoundError(f"League or active config not found: {league_id}")

        cache_key = f"league_ctx:{league.active_config_version_id}"
        cached = await _redis_get(cache_key)
        if cached is not None:
            return cls.from_dict(cached)

        cfg = await db.get(LeagueConfigVersion, league.active_config_version_id)
        if cfg is None:
            raise NotFoundError(f"Config version missing for league {league_id}")

        ctx = cls(
            league_id=str(league.id),
            config_version_id=str(cfg.id),
            scoring=ScoringConfig.model_validate(cfg.scoring_json),
            roster=RosterConfig.model_validate(cfg.roster_json),
            waivers=WaiverConfig.model_validate(cfg.waivers_json),
            keeper_dynasty=KeeperDynastyConfig.model_validate(cfg.keeper_dynasty_json),
            season=SeasonConfig.model_validate(cfg.season_json),
        )
        # Validate as a bundle for cross-field rules
        LeagueConfigBundle(
            scoring=ctx.scoring,
            roster=ctx.roster,
            waivers=ctx.waivers,
            keeper_dynasty=ctx.keeper_dynasty,
            season=ctx.season,
        )
        await _redis_set(cache_key, ctx.to_dict())
        return ctx

    def to_dict(self) -> dict:
        return {
            "league_id": self.league_id,
            "config_version_id": self.config_version_id,
            "scoring": self.scoring.model_dump(mode="json"),
            "roster": self.roster.model_dump(mode="json"),
            "waivers": self.waivers.model_dump(mode="json"),
            "keeper_dynasty": self.keeper_dynasty.model_dump(mode="json"),
            "season": self.season.model_dump(mode="json"),
        }

    @classmethod
    def from_dict(cls, data: dict) -> LeagueContext:
        return cls(
            league_id=data["league_id"],
            config_version_id=data["config_version_id"],
            scoring=ScoringConfig.model_validate(data["scoring"]),
            roster=RosterConfig.model_validate(data["roster"]),
            waivers=WaiverConfig.model_validate(data["waivers"]),
            keeper_dynasty=KeeperDynastyConfig.model_validate(data["keeper_dynasty"]),
            season=SeasonConfig.model_validate(data["season"]),
        )


async def _redis_get(key: str) -> dict | None:
    try:
        import redis.asyncio as redis

        client = redis.from_url(get_settings().redis_url, decode_responses=True)
        try:
            raw = await client.get(key)
            return json.loads(raw) if raw else None
        finally:
            await client.aclose()
    except Exception:
        logger.debug("Redis unavailable for LeagueContext cache get", exc_info=True)
        return None


async def _redis_set(key: str, value: dict) -> None:
    try:
        import redis.asyncio as redis

        client = redis.from_url(get_settings().redis_url, decode_responses=True)
        try:
            # Immutable config versions: infinite TTL is safe
            await client.set(key, json.dumps(value))
        finally:
            await client.aclose()
    except Exception:
        logger.debug("Redis unavailable for LeagueContext cache set", exc_info=True)


async def get_league_row(db: AsyncSession, league_id: str) -> League:
    league = await db.scalar(select(League).where(League.id == UUID(league_id)))
    if league is None:
        raise NotFoundError(f"League not found: {league_id}")
    return league


# silence unused import warning for asdict in type checkers that may flag it
_ = asdict
