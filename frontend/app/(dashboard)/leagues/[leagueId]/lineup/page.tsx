"use client";

import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { useParams } from "next/navigation";
import { AppShell } from "@/components/AppShell";
import { MetaPill, PageHeader } from "@/components/PageHeader";
import { listTeams, optimizeLineup } from "@/lib/api-client";
import { slotRank, sortSlots } from "@/lib/lineup";

type Mode = "expected_value" | "floor" | "ceiling";

const MODE_HELP: Record<Mode, string> = {
  expected_value: "Best average week",
  floor: "Safer floor",
  ceiling: "Boom lineup",
};

export default function LineupPage() {
  const params = useParams<{ leagueId: string }>();
  const leagueId = params.leagueId;
  const [mode, setMode] = useState<Mode>("expected_value");

  const teams = useQuery({
    queryKey: ["teams", leagueId],
    queryFn: () => listTeams(leagueId),
  });
  const teamId =
    teams.data?.find((t) => t.is_yours)?.id ??
    teams.data?.find((t) => t.user_id)?.id ??
    teams.data?.[0]?.id ??
    null;

  const optimized = useQuery({
    queryKey: ["lineup", leagueId, teamId, mode],
    queryFn: () => optimizeLineup(leagueId, teamId!, mode),
    enabled: !!teamId,
  });

  const lineup = optimized.data?.lineup ?? {};
  const starterCards = sortSlots(Object.entries(lineup)).flatMap(([slot, players]) =>
    players.map((p, idx) => ({ slot, player: p, key: `${slot}-${p.player_id}-${idx}` })),
  );
  const bench = [...(optimized.data?.unused ?? [])].sort((a, b) => {
    const pos = slotRank(a.position) - slotRank(b.position);
    if (pos !== 0) return pos;
    return (b.projected_points ?? 0) - (a.projected_points ?? 0);
  });
  const changes = optimized.data?.changes ?? [];
  const week = optimized.data?.week;

  return (
    <AppShell leagueId={leagueId}>
      <PageHeader
        title="Lineup"
        subtitle={week ? `Week ${week} starters` : "This week’s starters"}
        meta={
          optimized.data ? (
            <>
              <MetaPill>{optimized.data.expected_points.toFixed(1)} expected</MetaPill>
              {optimized.data.current_points != null ? (
                <MetaPill>Current {optimized.data.current_points.toFixed(1)}</MetaPill>
              ) : null}
            </>
          ) : null
        }
      />

      <div className="mt-6 flex flex-wrap gap-2">
        {(["expected_value", "floor", "ceiling"] as Mode[]).map((m) => (
          <button
            key={m}
            type="button"
            onClick={() => setMode(m)}
            className={`rounded-md border px-3 py-1.5 text-xs uppercase tracking-[0.14em] ${
              mode === m ? "border-accent bg-accentSoft text-accent" : "border-line text-mist"
            }`}
          >
            {m.replace("_", " ")}
          </button>
        ))}
      </div>
      <p className="mt-2 text-xs text-mist">{MODE_HELP[mode]}</p>

      {optimized.isError ? (
        <p className="mt-4 text-sm text-danger">{(optimized.error as Error).message}</p>
      ) : null}

      <section className="mt-6">
        <p className="label-caps">This week</p>
        {optimized.isLoading ? (
          <div className="mt-2 rounded-xl border border-line bg-surface/90 px-4 py-6 text-sm text-mist">
            Checking your lineup…
          </div>
        ) : changes.length === 0 ? (
          <div className="mt-2 rounded-xl border border-accent/25 bg-accentSoft/50 px-4 py-4">
            <p className="font-medium text-ink">No changes recommended this week</p>
            <p className="mt-1 text-sm text-mist">Your current starters already match the optimal set.</p>
          </div>
        ) : (
          <div className="mt-2 grid gap-3 md:grid-cols-2">
            {changes.map((c, i) => (
              <article
                key={`${c.action}-${c.start?.player_id ?? c.sit?.player_id}-${i}`}
                className="rounded-xl border border-line bg-surface/90 p-4"
              >
                <div className="flex flex-wrap items-center gap-2">
                  <MetaPill>{c.action === "swap" ? "Swap" : c.action === "start" ? "Start" : "Sit"}</MetaPill>
                  <MetaPill>{c.reason}</MetaPill>
                  {c.delta ? (
                    <MetaPill>
                      {c.delta >= 0 ? "+" : ""}
                      {c.delta.toFixed(1)} pts
                    </MetaPill>
                  ) : null}
                </div>
                <div className="mt-3 grid gap-2 sm:grid-cols-2">
                  {c.start ? (
                    <div className="rounded-lg border border-accent/30 bg-accentSoft/40 px-3 py-2">
                      <p className="label-caps">Start</p>
                      <p className="mt-1 font-medium text-ink">{c.start.name}</p>
                      <p className="text-xs text-mist">
                        {c.start.slot || c.start.position} · {c.start.projected_points.toFixed(1)}
                      </p>
                    </div>
                  ) : null}
                  {c.sit ? (
                    <div className="rounded-lg border border-line bg-canvas/60 px-3 py-2">
                      <p className="label-caps">Sit</p>
                      <p className="mt-1 font-medium text-ink">{c.sit.name}</p>
                      <p className="text-xs text-mist">
                        {c.sit.slot || c.sit.position} · {c.sit.projected_points.toFixed(1)}
                      </p>
                    </div>
                  ) : null}
                </div>
              </article>
            ))}
          </div>
        )}
      </section>

      <div className="mt-8 grid gap-6 lg:grid-cols-[minmax(0,1.4fr)_minmax(0,1fr)]">
        <section>
          <h2 className="font-display text-lg font-semibold">Starters</h2>
          <div className="mt-3 grid gap-3 sm:grid-cols-2">
            {optimized.isLoading ? (
              <div className="rounded-xl border border-line bg-surface/90 px-4 py-8 text-sm text-mist">
                Optimizing lineup…
              </div>
            ) : starterCards.length === 0 ? (
              <div className="rounded-xl border border-line bg-surface/90 px-4 py-8 text-sm text-mist">
                No starters returned.
              </div>
            ) : (
              starterCards.map(({ slot, player, key }) => (
                <article key={key} className="rounded-xl border border-line bg-surface/90 px-4 py-3">
                  <p className="label-caps">{slot}</p>
                  <p className="mt-1 truncate font-medium text-ink">{player.name}</p>
                  <div className="mt-2 flex items-center justify-between gap-2 text-sm">
                    {player.position && player.position !== slot ? (
                      <span className="text-mist">{player.position}</span>
                    ) : (
                      <span />
                    )}
                    <span className="tabular-nums text-accent">
                      {player.projected_points.toFixed(1)}
                    </span>
                  </div>
                </article>
              ))
            )}
          </div>
        </section>

        <section>
          <h2 className="font-display text-lg font-semibold">Bench</h2>
          <div className="mt-3 grid gap-2">
            {bench.length === 0 && !optimized.isLoading ? (
              <div className="rounded-xl border border-line bg-surface/90 px-4 py-8 text-sm text-mist">
                No unused players.
              </div>
            ) : (
              bench.map((p) => (
                <article
                  key={p.player_id}
                  className="flex items-center justify-between gap-3 rounded-xl border border-line bg-surface/90 px-4 py-3"
                >
                  <div className="min-w-0">
                    <p className="truncate font-medium text-ink">{p.name}</p>
                    <p className="text-xs text-mist">{p.position}</p>
                  </div>
                  <span className="tabular-nums text-mist">
                    {(p.projected_points ?? 0).toFixed(1)}
                  </span>
                </article>
              ))
            )}
          </div>
        </section>
      </div>
    </AppShell>
  );
}
