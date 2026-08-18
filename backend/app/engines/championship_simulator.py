"""Championship Monte Carlo simulator."""

from __future__ import annotations

import random
from collections import Counter
from dataclasses import dataclass

from app.core.league_context import LeagueContext
from app.engines.base import ExternalContext, RecommendationResult, Roster


@dataclass(frozen=True)
class TeamSeasonView:
    team_id: str
    name: str
    mean_score: float
    stddev: float
    # Remaining opponent team_ids by week index
    schedule: list[str]


def _sample_score(mean: float, stddev: float, rng: random.Random) -> float:
    return rng.gauss(mean, max(stddev, 1.0))


class ChampionshipSimulator:
    async def simulate(
        self,
        ctx: LeagueContext,
        *,
        teams: list[TeamSeasonView],
        user_team_id: str,
        n: int = 10_000,
        seed: int | None = 42,
    ) -> RecommendationResult:
        if not teams:
            return RecommendationResult(
                config_version_id=ctx.config_version_id,
                summary="No teams to simulate",
                data={},
            )
        by_id = {t.team_id: t for t in teams}
        playoff_slots = ctx.season.playoff_teams
        weeks = max((len(t.schedule) for t in teams), default=0) or 1
        rng = random.Random(seed)

        playoff_hits = 0
        champ_hits = 0
        seed_hist: Counter[int] = Counter()

        for run in range(n):
            wins = {t.team_id: 0 for t in teams}
            pf = {t.team_id: 0.0 for t in teams}
            for w in range(weeks):
                played: set[str] = set()
                for t in teams:
                    if t.team_id in played:
                        continue
                    opp_id = t.schedule[w] if w < len(t.schedule) else None
                    if not opp_id or opp_id not in by_id:
                        score = _sample_score(t.mean_score, t.stddev, rng)
                        pf[t.team_id] += score
                        played.add(t.team_id)
                        continue
                    opp = by_id[opp_id]
                    a = _sample_score(t.mean_score, t.stddev, rng)
                    b = _sample_score(opp.mean_score, opp.stddev, rng)
                    pf[t.team_id] += a
                    pf[opp.team_id] += b
                    if a >= b:
                        wins[t.team_id] += 1
                    else:
                        wins[opp.team_id] += 1
                    played.add(t.team_id)
                    played.add(opp.team_id)

            standings = sorted(
                teams,
                key=lambda t: (wins[t.team_id], pf[t.team_id]),
                reverse=True,
            )
            seeds = {t.team_id: i + 1 for i, t in enumerate(standings)}
            user_seed = seeds[user_team_id]
            seed_hist[user_seed] += 1
            if user_seed <= playoff_slots:
                playoff_hits += 1
                # Crude playoff: #1 wins championship with probability decaying by seed
                if rng.random() < max(0.08, 0.55 - 0.07 * (user_seed - 1)):
                    champ_hits += 1

        playoff_p = playoff_hits / n
        champ_p = champ_hits / n
        hist = {
            str(k): round(v / n, 4)
            for k, v in sorted(seed_hist.items())
        }

        # Sensitivity: re-run smaller N conditioned on week-0 result flip
        sens = self._sensitivity(
            ctx,
            teams,
            user_team_id,
            n=max(1000, n // 5),
            seed=(seed or 0) + 1,
        )

        return RecommendationResult(
            config_version_id=ctx.config_version_id,
            summary=(
                f"Playoff odds {playoff_p:.0%}, championship odds {champ_p:.0%} "
                f"({n:,} sims)."
            ),
            data={
                "n_simulations": n,
                "playoff_probability": round(playoff_p, 4),
                "championship_probability": round(champ_p, 4),
                "seed_distribution": hist,
                "sensitivity": sens,
            },
        )

    def _sensitivity(
        self,
        ctx: LeagueContext,
        teams: list[TeamSeasonView],
        user_team_id: str,
        *,
        n: int,
        seed: int,
    ) -> dict:
        """Which single upcoming result most swings playoff odds (week-0 matchup)."""
        user = next(t for t in teams if t.team_id == user_team_id)
        if not user.schedule:
            return {"note": "No remaining schedule"}
        opp_id = user.schedule[0]
        base = self._playoff_rate(ctx, teams, user_team_id, n=n, seed=seed, force_week0=None)
        win = self._playoff_rate(
            ctx, teams, user_team_id, n=n, seed=seed, force_week0=(user_team_id, True)
        )
        loss = self._playoff_rate(
            ctx, teams, user_team_id, n=n, seed=seed, force_week0=(user_team_id, False)
        )
        return {
            "matchup": {"team_id": user_team_id, "opponent_id": opp_id, "week_offset": 0},
            "playoff_prob_baseline": round(base, 4),
            "playoff_prob_if_win": round(win, 4),
            "playoff_prob_if_loss": round(loss, 4),
            "swing": round(abs(win - loss), 4),
        }

    def _playoff_rate(
        self,
        ctx: LeagueContext,
        teams: list[TeamSeasonView],
        user_team_id: str,
        *,
        n: int,
        seed: int,
        force_week0: tuple[str, bool] | None,
    ) -> float:
        by_id = {t.team_id: t for t in teams}
        playoff_slots = ctx.season.playoff_teams
        weeks = max((len(t.schedule) for t in teams), default=0) or 1
        rng = random.Random(seed)
        hits = 0
        for _ in range(n):
            wins = {t.team_id: 0 for t in teams}
            pf = {t.team_id: 0.0 for t in teams}
            for w in range(weeks):
                played: set[str] = set()
                for t in teams:
                    if t.team_id in played:
                        continue
                    opp_id = t.schedule[w] if w < len(t.schedule) else None
                    if not opp_id or opp_id not in by_id:
                        pf[t.team_id] += _sample_score(t.mean_score, t.stddev, rng)
                        played.add(t.team_id)
                        continue
                    opp = by_id[opp_id]
                    a = _sample_score(t.mean_score, t.stddev, rng)
                    b = _sample_score(opp.mean_score, opp.stddev, rng)
                    if w == 0 and force_week0 and t.team_id == force_week0[0]:
                        if force_week0[1]:
                            a, b = max(a, b) + 1, min(a, b)
                        else:
                            a, b = min(a, b), max(a, b) + 1
                    pf[t.team_id] += a
                    pf[opp.team_id] += b
                    winner = t.team_id if a >= b else opp.team_id
                    wins[winner] += 1
                    played.add(t.team_id)
                    played.add(opp.team_id)
            standings = sorted(
                teams, key=lambda t: (wins[t.team_id], pf[t.team_id]), reverse=True
            )
            if standings.index(by_id[user_team_id]) < playoff_slots:
                hits += 1
        return hits / n

    async def run(
        self,
        ctx: LeagueContext,
        roster: Roster,
        stats,
        projections,
        context: ExternalContext,
    ) -> RecommendationResult:
        _ = stats, projections, context
        # Protocol shim — use simulate() with league team views
        return RecommendationResult(
            config_version_id=ctx.config_version_id,
            summary="Use /simulate/championship with league team projections",
            data={"team_id": roster.team_id},
        )
