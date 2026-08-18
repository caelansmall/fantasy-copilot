"""Shared helpers to build engine roster views from DB rows."""

from __future__ import annotations

from collections import defaultdict
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import NotFoundError
from app.core.league_context import LeagueContext
from app.engines.base import ExternalContext, Roster, RosterPlayerView
from app.engines.team_analyzer import TeamAnalyzer
from app.scoring.positional_value import canonical_position, position_asset_scores
from app.models.league import League
from app.models.player import Player, PlayerPlatformId
from app.models.projection import Projection
from app.models.roster import Roster as RosterModel
from app.models.roster import RosterPlayer
from app.models.team import Team
from app.providers.stats_provider import DbPlayerStatsProvider, DbProjectionProvider
from app.scoring.engine import compute_points
from app.services.heuristic_projections import ensure_projection
from app.services.league_sync import get_team_roster_view
from app.services.player_eligibility import player_is_claimable, sleeper_meta_is_current


def _parse_birthdate(value: object):
    from datetime import date as _date

    if isinstance(value, _date):
        return value
    if isinstance(value, str) and len(value) >= 10:
        try:
            return _date.fromisoformat(value[:10])
        except ValueError:
            return None
    return None


def _player_age(player: Player, season: int) -> int | None:
    if player.birthdate is not None:
        return season - player.birthdate.year
    if player.draft_year is not None:
        return max(20, season - player.draft_year + 21)
    return None


def _player_view(
    player: Player,
    slot: str,
    points: float,
    floor: float | None,
    ceiling: float | None,
    season: int,
) -> RosterPlayerView:
    return RosterPlayerView(
        player_id=str(player.id),
        full_name=player.full_name,
        position=canonical_position(player.position),
        slot=slot,
        status=player.status,
        bye_week=player.bye_week,
        projected_points=points,
        floor_points=floor,
        ceiling_points=ceiling,
        nfl_team=player.nfl_team,
        search_rank=player.search_rank,
        age=_player_age(player, season),
        draft_year=player.draft_year,
    )


def _points_from_proj(
    ctx: LeagueContext, proj: Projection, *, position: str | None = None
) -> tuple[float, float | None, float | None]:
    points = compute_points(
        {k: float(v) for k, v in proj.raw_projection.items()},
        ctx.scoring,
        position=position,
    )
    floor = (
        compute_points(
            {k: float(v) for k, v in proj.floor_json.items()},
            ctx.scoring,
            position=position,
        )
        if proj.floor_json
        else None
    )
    ceiling = (
        compute_points(
            {k: float(v) for k, v in proj.ceiling_json.items()},
            ctx.scoring,
            position=position,
        )
        if proj.ceiling_json
        else None
    )
    return points, floor, ceiling


async def projection_points_for_player(
    db: AsyncSession,
    ctx: LeagueContext,
    player_id: UUID,
    week: int,
    season: int,
) -> tuple[float, float | None, float | None]:
    player = await db.get(Player, player_id)
    if player is None:
        return 0.0, None, None
    proj = await ensure_projection(db, player, week, season)
    return _points_from_proj(ctx, proj, position=player.position)


async def build_roster_player_views(
    db: AsyncSession,
    ctx: LeagueContext,
    roster: RosterModel,
    rows: list[tuple[RosterPlayer, Player]],
) -> list[RosterPlayerView]:
    views: list[RosterPlayerView] = []
    week = roster.week or ctx.season.current_week
    season = roster.season or ctx.season.current_season
    await _hydrate_search_ranks(db, [player for _, player in rows])
    for rp, player in rows:
        points, floor, ceiling = await projection_points_for_player(
            db, ctx, player.id, week, season
        )
        views.append(
            _player_view(player, rp.slot, points, floor, ceiling, season)
        )
    await db.commit()
    return views


async def load_team_roster(
    db: AsyncSession,
    ctx: LeagueContext,
    league_id: str,
    team_id: str,
) -> tuple[Roster, list[tuple[RosterPlayer, Player]]]:
    try:
        roster_model, rows, _ = await get_team_roster_view(
            db,
            UUID(league_id),
            UUID(team_id),
            week=ctx.season.current_week,
            season=ctx.season.current_season,
        )
    except NotFoundError:
        roster_model, rows, _ = await get_team_roster_view(
            db, UUID(league_id), UUID(team_id)
        )
    views = await build_roster_player_views(db, ctx, roster_model, rows)
    roster = Roster(
        team_id=team_id,
        week=roster_model.week,
        season=roster_model.season,
        players=views,
    )
    return roster, rows


async def league_vor_samples(
    db: AsyncSession,
    ctx: LeagueContext,
    league_id: str,
    *,
    skip_team_id: str | None = None,
) -> dict[str, list[float]]:
    """Starter+bench VOR-like scores per position across league rosters."""
    teams = (
        await db.scalars(select(Team).where(Team.league_id == UUID(league_id)))
    ).all()
    samples: dict[str, list[float]] = defaultdict(list)
    for team in teams:
        if skip_team_id and str(team.id) == skip_team_id:
            continue
        try:
            roster, _ = await load_team_roster(db, ctx, league_id, str(team.id))
        except Exception:
            continue
        for pos, score in position_asset_scores(ctx, roster.players).items():
            samples[pos].append(score)
    return dict(samples)


async def analyze_with_league(
    db: AsyncSession,
    ctx: LeagueContext,
    league_id: str,
    roster: Roster,
) -> dict:
    samples = await league_vor_samples(db, ctx, league_id, skip_team_id=roster.team_id)
    # include this roster so percentile has a self point
    result = await TeamAnalyzer().run(
        ctx,
        roster,
        DbPlayerStatsProvider(db),
        DbProjectionProvider(db, ctx.scoring),
        ExternalContext(league_vor_samples=samples),
    )
    return result.data


async def positional_grades(
    db: AsyncSession,
    ctx: LeagueContext,
    roster: Roster,
    *,
    league_id: str | None = None,
) -> dict[str, str]:
    samples: dict[str, list[float]] = {}
    if league_id:
        samples = await league_vor_samples(db, ctx, league_id, skip_team_id=roster.team_id)
    result = await TeamAnalyzer().run(
        ctx,
        roster,
        DbPlayerStatsProvider(db),
        DbProjectionProvider(db, ctx.scoring),
        ExternalContext(league_vor_samples=samples),
    )
    grades = result.data.get("grades", {})
    return {pos: g.get("grade", "C") for pos, g in grades.items()}


async def load_players_as_views(
    db: AsyncSession,
    ctx: LeagueContext,
    player_ids: list[str],
    *,
    week: int,
    season: int,
) -> list[RosterPlayerView]:
    views: list[RosterPlayerView] = []
    loaded = [await db.get(Player, UUID(pid)) for pid in player_ids]
    await _hydrate_search_ranks(db, [p for p in loaded if p is not None])
    for player in loaded:
        if player is None:
            continue
        points, floor, ceiling = await projection_points_for_player(
            db, ctx, player.id, week, season
        )
        views.append(_player_view(player, "BN", points, floor, ceiling, season))
    await db.commit()
    return views


async def _hydrate_search_ranks(db: AsyncSession, players: list[Player]) -> None:
    if not players:
        return
    mappings = (
        await db.scalars(
            select(PlayerPlatformId).where(
                PlayerPlatformId.platform == "sleeper",
                PlayerPlatformId.player_id.in_([p.id for p in players]),
            )
        )
    ).all()
    if not mappings:
        return
    try:
        from app.adapters.sleeper import SleeperAdapter

        adapter = SleeperAdapter()
        try:
            nfl = await adapter.fetch_nfl_players()
        finally:
            await adapter.aclose()
    except Exception:
        return
    by_player = {m.player_id: m.platform_player_id for m in mappings}
    for player in players:
        pid = by_player.get(player.id)
        if not pid:
            continue
        meta = nfl.get(pid) or {}
        rank = meta.get("search_rank")
        if isinstance(rank, int):
            player.search_rank = rank
        years = meta.get("years_exp")
        if player.draft_year is None and isinstance(years, int):
            # Season-agnostic: drafted ~ (current year - years_exp)
            from datetime import date as _date

            player.draft_year = _date.today().year - max(years, 0)
        team = meta.get("team")
        if team and not player.nfl_team:
            player.nfl_team = str(team)[:8]


async def _league_owned_player_ids(db: AsyncSession, league_id: str) -> set[UUID]:
    """Every player on any team in this league, regardless of roster week."""
    return set(
        (
            await db.scalars(
                select(RosterPlayer.player_id)
                .join(RosterModel, RosterModel.id == RosterPlayer.roster_id)
                .join(Team, Team.id == RosterModel.team_id)
                .where(Team.league_id == UUID(league_id))
            )
        ).all()
    )


async def unrostered_candidates(
    db: AsyncSession,
    ctx: LeagueContext,
    league_id: str,
) -> list[RosterPlayerView]:
    """True free agents: not on any roster in this league."""
    week = ctx.season.current_week
    season = ctx.season.current_season
    owned_ids = await _league_owned_player_ids(db, league_id)
    league = await db.get(League, UUID(league_id))

    if league is not None and league.platform == "sleeper":
        out = await _sleeper_free_agents(db, ctx, league, owned_ids, week, season)
    else:
        out = await _local_free_agents(db, ctx, owned_ids, week, season)

    await db.commit()
    out.sort(key=lambda p: p.projected_points, reverse=True)
    return out[:40]


async def _local_free_agents(
    db: AsyncSession,
    ctx: LeagueContext,
    owned_ids: set[UUID],
    week: int,
    season: int,
) -> list[RosterPlayerView]:
    """Demo/manual leagues: unowned players that are not rostered in this league."""
    players = (await db.scalars(select(Player))).all()
    out: list[RosterPlayerView] = []
    for player in players:
        if player.id in owned_ids:
            continue
        if player.position.upper() not in ("QB", "RB", "WR", "TE", "K", "DEF", "DST"):
            continue
        if not player_is_claimable(player, season):
            continue
        view = await _fa_view(db, ctx, player, week, season)
        if view:
            out.append(view)
    return out


async def _sleeper_free_agents(
    db: AsyncSession,
    ctx: LeagueContext,
    league: League,
    owned_ids: set[UUID],
    week: int,
    season: int,
) -> list[RosterPlayerView]:
    """Players not on any Sleeper roster in this league (live rosters preferred)."""
    from app.adapters.sleeper import SleeperAdapter

    adapter = SleeperAdapter()
    try:
        try:
            live = await adapter.fetch_rosters(league.external_id)
        except Exception:
            live = []
        owned_sleeper: set[str] = set()
        for row in live:
            owned_sleeper.update(row.player_ids)
        if not owned_sleeper and owned_ids:
            owned_sleeper = set(
                (
                    await db.scalars(
                        select(PlayerPlatformId.platform_player_id).where(
                            PlayerPlatformId.platform == "sleeper",
                            PlayerPlatformId.player_id.in_(owned_ids),
                        )
                    )
                ).all()
            )
        try:
            nfl = await adapter.fetch_nfl_players()
        except Exception:
            return []
    finally:
        await adapter.aclose()

    ranked: list[tuple[int, str, dict]] = []
    for pid, meta in nfl.items():
        if pid in owned_sleeper:
            continue
        pos = str(meta.get("position") or "")
        if pos not in ("QB", "RB", "WR", "TE", "K", "DEF"):
            continue
        if not sleeper_meta_is_current(meta, season):
            continue
        rank = meta.get("search_rank")
        rank_i = int(rank) if isinstance(rank, int) else 9_999
        ranked.append((rank_i, pid, meta))
    ranked.sort(key=lambda x: x[0])

    created: list[RosterPlayerView] = []
    for rank_i, pid, meta in ranked[:80]:
        mapping = await db.scalar(
            select(PlayerPlatformId).where(
                PlayerPlatformId.platform == "sleeper",
                PlayerPlatformId.platform_player_id == pid,
            )
        )
        birth = _parse_birthdate(meta.get("birth_date"))
        if mapping:
            player = await db.get(Player, mapping.player_id)
            if player:
                if rank_i < 9_999:
                    player.search_rank = rank_i
                if birth and player.birthdate is None:
                    player.birthdate = birth
                if meta.get("team"):
                    player.nfl_team = str(meta.get("team"))[:8]
                player.status = str(meta.get("status") or "active").lower().replace(" ", "_")
        else:
            player = Player(
                full_name=str(meta.get("full_name") or f"Player {pid}"),
                position=str(meta.get("position") or "FLEX"),
                nfl_team=str(meta.get("team")),
                status=str(meta.get("status") or "active").lower().replace(" ", "_"),
                bye_week=meta.get("bye_week") if isinstance(meta.get("bye_week"), int) else None,
                search_rank=rank_i if rank_i < 9_999 else None,
                birthdate=birth,
            )
            db.add(player)
            await db.flush()
            db.add(
                PlayerPlatformId(
                    player_id=player.id, platform="sleeper", platform_player_id=pid
                )
            )
        if player is None or player.id in owned_ids:
            continue
        if not player_is_claimable(player, season):
            continue
        view = await _fa_view(db, ctx, player, week, season)
        if view:
            created.append(view)
    return created


async def _fa_view(
    db: AsyncSession,
    ctx: LeagueContext,
    player: Player,
    week: int,
    season: int,
) -> RosterPlayerView | None:
    proj = await ensure_projection(db, player, week, season)
    points, floor, ceiling = _points_from_proj(ctx, proj)
    if points <= 0:
        return None
    return _player_view(player, "FA", points, floor, ceiling, season)
