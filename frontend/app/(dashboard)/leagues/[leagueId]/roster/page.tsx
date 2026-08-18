"use client";

import { Suspense, useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useParams, useSearchParams } from "next/navigation";
import { AppShell } from "@/components/AppShell";
import { MetaPill, PageHeader } from "@/components/PageHeader";
import {
  claimTeam,
  getAnalysis,
  getRoster,
  listLeagues,
  listTeams,
} from "@/lib/api-client";
import { GradeBadge } from "@/components/GradeBadge";
import { sortBySlot } from "@/lib/lineup";

function isStubName(name: string) {
  return /^Player\s+\d+$/i.test(name);
}

export default function RosterPage() {
  return (
    <Suspense fallback={<div className="p-10 text-mist">Loading roster…</div>}>
      <RosterPageInner />
    </Suspense>
  );
}

function RosterPageInner() {
  const params = useParams<{ leagueId: string }>();
  const search = useSearchParams();
  const leagueId = params.leagueId;
  const justSynced = search.get("synced") === "1";
  const qc = useQueryClient();
  const [picked, setPicked] = useState<string>("");

  const leagues = useQuery({ queryKey: ["leagues"], queryFn: listLeagues });
  const league = leagues.data?.find((l) => l.id === leagueId);

  const teams = useQuery({
    queryKey: ["teams", leagueId],
    queryFn: () => listTeams(leagueId),
  });

  const yourTeam =
    teams.data?.find((t) => t.is_yours) ??
    teams.data?.find((t) => t.user_id) ??
    null;
  const teamId = yourTeam?.id ?? teams.data?.[0]?.id ?? null;

  const roster = useQuery({
    queryKey: ["roster", leagueId, teamId],
    queryFn: () => getRoster(leagueId, teamId!),
    enabled: !!teamId,
  });

  const analysis = useQuery({
    queryKey: ["analysis", leagueId, teamId, roster.data?.config_version_id],
    queryFn: () => getAnalysis(leagueId, teamId!),
    enabled: !!teamId,
  });

  const claim = useMutation({
    mutationFn: (id: string) => claimTeam(leagueId, id),
    onSuccess: async () => {
      await qc.invalidateQueries({ queryKey: ["teams", leagueId] });
      await qc.invalidateQueries({ queryKey: ["leagues"] });
      setPicked("");
    },
  });

  const stubCount = useMemo(
    () => (roster.data?.players ?? []).filter((p) => isStubName(p.full_name)).length,
    [roster.data],
  );

  const starters = sortBySlot(
    (roster.data?.players ?? []).filter(
      (p) => !["BN", "BENCH", "IR", "TAXI", "RESERVE"].includes(p.slot),
    ),
  );
  const bench = sortBySlot(
    (roster.data?.players ?? []).filter((p) =>
      ["BN", "BENCH", "IR", "TAXI", "RESERVE"].includes(p.slot),
    ),
  );

  return (
    <AppShell leagueId={leagueId} leagueName={league?.name}>
      <PageHeader
        title={yourTeam?.name ?? "Roster"}
        subtitle={
          analysis.data?.summary ??
          "Loading grades scored with this league’s actual rules…"
        }
        meta={
          <>
            {league?.scoring_label ? <MetaPill>{league.scoring_label}</MetaPill> : null}
            {league?.format ? <MetaPill>{league.format}</MetaPill> : null}
            {roster.data ? (
              <MetaPill>
                Week {roster.data.week} · {roster.data.season}
              </MetaPill>
            ) : null}
            {league?.is_demo || league?.platform === "manual" ? (
              <MetaPill>Demo data</MetaPill>
            ) : (
              <MetaPill>Sleeper sync</MetaPill>
            )}
          </>
        }
      />

      {justSynced ? (
        <div className="mt-6 rounded-xl border border-accent/25 bg-accentSoft/60 px-4 py-3 text-sm text-ink animate-rise">
          Sync finished. You&apos;re viewing{" "}
          <strong>{yourTeam?.name ?? "your team"}</strong>
          {stubCount > 0
            ? ` — ${stubCount} players still lack names (reconnect the league to refresh).`
            : " with real player names from Sleeper."}
        </div>
      ) : null}

      {stubCount > 0 && !justSynced ? (
        <div className="mt-6 rounded-xl border border-warn/30 bg-warn/10 px-4 py-3 text-sm text-ink">
          {stubCount} roster spots show as &quot;Player #####&quot;. Reconnect this league
          from the Leagues page so we can download Sleeper&apos;s NFL name directory.
        </div>
      ) : null}

      <section className="panel mt-6 p-4 sm:p-5 animate-rise-delayed">
        <p className="label-caps">Your team</p>
        <p className="mt-1 text-sm text-mist">
          Advice uses the team marked as yours. If the wrong club was linked, pick the
          right one.
        </p>
        <div className="mt-3 flex flex-wrap items-end gap-3">
          <label className="min-w-[14rem] flex-1">
            <span className="sr-only">Select team</span>
            <select
              className="input-field"
              value={picked || teamId || ""}
              onChange={(e) => setPicked(e.target.value)}
            >
              {(teams.data ?? []).map((t) => (
                <option key={t.id} value={t.id}>
                  {t.name}
                  {t.is_yours ? " (yours)" : ""}
                </option>
              ))}
            </select>
          </label>
          <button
            type="button"
            className="btn-primary"
            disabled={!picked || picked === teamId || claim.isPending}
            onClick={() => claim.mutate(picked)}
          >
            {claim.isPending ? "Saving…" : "Make this my team"}
          </button>
        </div>
        {claim.isError ? (
          <p className="mt-2 text-sm text-danger">{(claim.error as Error).message}</p>
        ) : null}
      </section>

      {analysis.data ? (
        <>
          <p className="mt-6 text-sm text-mist">
            {analysis.data.grades &&
            Object.values(analysis.data.grades).some((g) => g.mode === "dynasty")
              ? "Dynasty grades: age, remaining prime, talent/upside, and handcuffs — not just this week."
              : "Season grades: this year’s production and roster depth only."}
          </p>
          <div className="mt-3 grid grid-cols-2 gap-2 sm:grid-cols-4 lg:grid-cols-6 animate-rise-delayed">
            {Object.entries(analysis.data.grades).map(([pos, g]) => (
              <div
                key={pos}
                className="rounded-xl border border-line bg-surface px-3 py-3 text-center"
              >
                <div className="label-caps">{pos}</div>
                <div className="mt-1 font-display text-2xl font-bold text-accent">{g.grade}</div>
              </div>
            ))}
          </div>
        </>
      ) : null}

      <RosterTable title="Starters" players={starters} loading={roster.isLoading} />
      <RosterTable title="Bench / IR" players={bench} loading={roster.isLoading} />

      {roster.isError ? (
        <p className="mt-4 text-sm text-danger">{(roster.error as Error).message}</p>
      ) : null}
    </AppShell>
  );
}

function RosterTable({
  title,
  players,
  loading,
}: {
  title: string;
  players: Array<{
    player_id: string;
    full_name: string;
    position: string;
    slot: string;
    status: string | null;
    projected_points: number;
    grade?: string | null;
  }>;
  loading: boolean;
}) {
  return (
    <section className="mt-8">
      <h2 className="font-display text-lg font-semibold text-ink">{title}</h2>
      <div className="mt-3 overflow-hidden rounded-xl border border-line bg-surface/90">
        <table className="w-full text-left text-sm">
          <thead className="border-b border-line bg-canvas/60 text-mist">
            <tr>
              <th className="px-4 py-2.5 font-medium">Player</th>
              <th className="px-2 py-2.5 font-medium">Pos</th>
              <th className="px-2 py-2.5 font-medium">Slot</th>
              <th className="hidden px-2 py-2.5 font-medium sm:table-cell">Status</th>
              <th className="px-4 py-2.5 text-right font-medium">Proj</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-line">
            {loading ? (
              <tr>
                <td colSpan={5} className="px-4 py-8 text-mist">
                  Loading roster…
                </td>
              </tr>
            ) : players.length === 0 ? (
              <tr>
                <td colSpan={5} className="px-4 py-8 text-mist">
                  No players in this group.
                </td>
              </tr>
            ) : (
              players.map((p) => {
                const stub = isStubName(p.full_name);
                return (
                  <tr key={`${p.player_id}-${p.slot}`} className="hover:bg-canvas/70">
                    <td className="px-4 py-3 font-medium text-ink">
                      <span className="inline-flex flex-wrap items-center gap-2">
                        {p.full_name}
                        {p.grade ? <GradeBadge grade={p.grade} compact /> : null}
                        {stub ? (
                          <span className="text-xs font-normal text-warn">unnamed</span>
                        ) : null}
                      </span>
                    </td>
                    <td className="px-2 py-3 text-mist">{p.position}</td>
                    <td className="px-2 py-3">
                      <span className="rounded-md bg-accentSoft px-1.5 py-0.5 text-xs font-semibold text-accent">
                        {p.slot}
                      </span>
                    </td>
                    <td className="hidden px-2 py-3 text-mist sm:table-cell">
                      {p.status ?? "—"}
                    </td>
                    <td className="px-4 py-3 text-right tabular-nums text-ink">
                      {p.projected_points.toFixed(1)}
                    </td>
                  </tr>
                );
              })
            )}
          </tbody>
        </table>
      </div>
    </section>
  );
}
