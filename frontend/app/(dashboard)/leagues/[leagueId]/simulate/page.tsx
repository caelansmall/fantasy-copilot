"use client";

import { useQuery } from "@tanstack/react-query";
import { useParams } from "next/navigation";
import { AppShell } from "@/components/AppShell";
import { MetaPill, PageHeader } from "@/components/PageHeader";
import { getChampionshipOdds, listTeams } from "@/lib/api-client";

export default function SimulatePage() {
  const params = useParams<{ leagueId: string }>();
  const leagueId = params.leagueId;

  const teams = useQuery({
    queryKey: ["teams", leagueId],
    queryFn: () => listTeams(leagueId),
  });
  const teamId =
    teams.data?.find((t) => t.is_yours)?.id ??
    teams.data?.find((t) => t.user_id)?.id ??
    teams.data?.[0]?.id ??
    null;

  const sim = useQuery({
    queryKey: ["simulate", leagueId, teamId],
    queryFn: () => getChampionshipOdds(leagueId, teamId!),
    enabled: !!teamId,
  });

  const dist = sim.data?.seed_distribution ?? {};
  const seedEntries = Object.entries(dist).sort(
    (a, b) => Number(a[0]) - Number(b[0]),
  );
  const playoffTeams = sim.data?.playoff_teams ?? 0;
  const n = sim.data?.n_simulations;

  return (
    <AppShell leagueId={leagueId}>
      <PageHeader
        title="Season simulator"
        subtitle="A Monte Carlo model: we replay the rest of the season thousands of times, sampling each team’s weekly score from its projected lineup, then rank the standings."
        meta={
          <>
            {n ? <MetaPill>{n.toLocaleString()} runs</MetaPill> : null}
            {sim.data?.league_size ? (
              <MetaPill>{sim.data.league_size}-team league</MetaPill>
            ) : null}
            {playoffTeams ? <MetaPill>{playoffTeams} playoff spots</MetaPill> : null}
            {sim.data?.current_week ? (
              <MetaPill>
                Week {sim.data.current_week}
                {sim.data.regular_season_weeks
                  ? ` / ${sim.data.regular_season_weeks}`
                  : ""}
              </MetaPill>
            ) : null}
          </>
        }
      />

      <div className="mt-6 grid gap-3 md:grid-cols-3">
        <ExplainCard
          title="Playoff odds"
          body="Share of simulations where you finish in a playoff seed. This is about making the field, not winning it."
        />
        <ExplainCard
          title="Championship odds"
          body="After you make the playoffs in a run, we apply a seed-weighted chance of winning the bracket. Lower seeds win less often."
        />
        <ExplainCard
          title="Sensitivity swing"
          body="How much your playoff odds move if you win vs lose the next modeled matchup. A large swing means this week matters."
        />
      </div>

      {sim.isError ? (
        <p className="mt-4 text-sm text-danger">{(sim.error as Error).message}</p>
      ) : null}
      {sim.isFetching ? (
        <p className="mt-4 text-sm text-mist">Running simulations…</p>
      ) : null}

      {sim.data?.status === "ready" ? (
        <div className="mt-8 grid gap-4 md:grid-cols-3">
          <Stat
            label="Playoff"
            value={`${((sim.data.playoff_probability ?? 0) * 100).toFixed(1)}%`}
            hint="Chance you qualify"
          />
          <Stat
            label="Championship"
            value={`${((sim.data.championship_probability ?? 0) * 100).toFixed(1)}%`}
            hint="Chance you win the league"
          />
          <Stat
            label="This-week swing"
            value={`${(((sim.data.sensitivity?.swing as number) ?? 0) * 100).toFixed(1)}%`}
            hint="Playoff odds, win vs loss"
          />
        </div>
      ) : null}

      {sim.data?.your_projected_score != null ? (
        <p className="mt-4 text-sm text-mist">
          Your modeled weekly score:{" "}
          <span className="font-medium text-ink">
            {sim.data.your_projected_score.toFixed(1)}
          </span>{" "}
          points (starters only).
        </p>
      ) : null}

      <section className="panel mt-8 p-5">
        <h2 className="font-display text-lg font-semibold">Seed distribution</h2>
        <p className="mt-1 text-sm text-mist">
          How often you finish as seed 1, 2, 3… across the runs. Bars that sit at or
          above the playoff cut ({playoffTeams || "n"} spots) are the ones that count
          toward playoff odds.
        </p>
        {seedEntries.length === 0 && !sim.isFetching ? (
          <p className="mt-6 text-sm text-mist">
            No seed chart yet. Connect a league with multiple teams, then refresh.
          </p>
        ) : (
          <ul className="mt-5 space-y-2">
            {seedEntries.map(([seed, p]) => {
              const inPlayoffs = playoffTeams ? Number(seed) <= playoffTeams : false;
              return (
                <li key={seed} className="flex items-center gap-3 text-sm">
                  <span className="w-16 text-mist">Seed {seed}</span>
                  <div className="h-2 flex-1 rounded-full bg-line">
                    <div
                      className={`h-2 rounded-full ${inPlayoffs ? "bg-accent" : "bg-mist/50"}`}
                      style={{ width: `${Math.min(100, Number(p) * 100)}%` }}
                    />
                  </div>
                  <span className="w-14 text-right tabular-nums">
                    {(Number(p) * 100).toFixed(1)}%
                  </span>
                </li>
              );
            })}
          </ul>
        )}
      </section>

      <p className="mt-6 max-w-3xl text-sm text-mist">
        {sim.data?.schedule_note ??
          "Remaining opponents are a synthetic rotation until live NFL schedules are synced. Treat the percentages as a model, not a forecast."}
      </p>
    </AppShell>
  );
}

function ExplainCard({ title, body }: { title: string; body: string }) {
  return (
    <div className="panel p-4">
      <h3 className="font-display text-sm font-semibold">{title}</h3>
      <p className="mt-1 text-sm text-mist">{body}</p>
    </div>
  );
}

function Stat({ label, value, hint }: { label: string; value: string; hint: string }) {
  return (
    <div className="panel px-4 py-5">
      <div className="label-caps">{label}</div>
      <div className="mt-2 font-display text-3xl text-accent">{value}</div>
      <p className="mt-1 text-xs text-mist">{hint}</p>
    </div>
  );
}
