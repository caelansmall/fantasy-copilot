"use client";

import { useQuery } from "@tanstack/react-query";
import { useParams } from "next/navigation";
import { AppShell } from "@/components/AppShell";
import { MetaPill, PageHeader } from "@/components/PageHeader";
import { getWaiverRecommendations, listTeams } from "@/lib/api-client";

export default function WaiversPage() {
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

  const waivers = useQuery({
    queryKey: ["waivers", leagueId, teamId],
    queryFn: () => getWaiverRecommendations(leagueId, teamId!),
    enabled: !!teamId,
  });

  const rows = waivers.data?.recommendations ?? [];
  const moves = waivers.data?.suggested_moves ?? [];

  return (
    <AppShell leagueId={leagueId}>
      <PageHeader
        title="Waivers"
        subtitle="Free agents not on any roster in this league."
        meta={
          <>
            <MetaPill>FAAB {waivers.data?.remaining_faab ?? "—"}</MetaPill>
            <MetaPill>{waivers.data?.weeks_remaining ?? "—"} weeks left</MetaPill>
          </>
        }
      />

      {waivers.isError ? (
        <p className="mt-4 text-sm text-danger">{(waivers.error as Error).message}</p>
      ) : null}

      <section className="mt-6">
        <p className="label-caps">Recommended moves</p>
        {waivers.isLoading ? (
          <div className="mt-2 rounded-xl border border-line bg-surface/90 px-4 py-6 text-sm text-mist">
            Ranking available free agents…
          </div>
        ) : moves.length === 0 ? (
          <div className="mt-2 rounded-xl border border-line bg-surface/90 px-4 py-4 text-sm text-mist">
            No pickups look worth a claim right now.
          </div>
        ) : (
          <div className="mt-2 grid gap-3 md:grid-cols-2">
            {moves.slice(0, 4).map((m) => (
              <article
                key={m.add.player_id}
                className="rounded-xl border border-line bg-surface/90 p-4"
              >
                <div className="flex flex-wrap items-center gap-2">
                  <MetaPill>{m.reason}</MetaPill>
                  <MetaPill>FAAB ${m.faab_bid}</MetaPill>
                </div>
                <div className="mt-3 grid gap-2 sm:grid-cols-2">
                  <div className="rounded-lg border border-accent/30 bg-accentSoft/40 px-3 py-2">
                    <p className="label-caps">Add</p>
                    <p className="mt-1 font-medium text-ink">{m.add.name}</p>
                    <p className="text-xs text-mist">
                      {m.add.position}
                      {m.add.projected_points != null
                        ? ` · ${m.add.projected_points.toFixed(1)} proj`
                        : ""}
                    </p>
                  </div>
                  <div className="rounded-lg border border-line bg-canvas/60 px-3 py-2">
                    <p className="label-caps">Drop</p>
                    {m.drop ? (
                      <>
                        <p className="mt-1 font-medium text-ink">{m.drop.name}</p>
                        <p className="text-xs text-mist">{m.drop.position}</p>
                      </>
                    ) : (
                      <p className="mt-1 text-sm text-mist">No drop needed</p>
                    )}
                  </div>
                </div>
              </article>
            ))}
          </div>
        )}
      </section>

      <div className="mt-8 overflow-hidden rounded-xl border border-line bg-surface/90">
        <table className="w-full text-left text-sm">
          <thead className="border-b border-line bg-canvas/60 text-mist">
            <tr>
              <th className="px-4 py-2.5 font-medium">Player</th>
              <th className="px-2 py-2.5 font-medium">Pos</th>
              <th className="hidden px-2 py-2.5 font-medium sm:table-cell">Why</th>
              <th className="px-2 py-2.5 text-right font-medium">Proj</th>
              <th className="px-2 py-2.5 text-right font-medium">ROS VOR</th>
              <th className="px-4 py-2.5 text-right font-medium">FAAB</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-line">
            {waivers.isLoading ? (
              <tr>
                <td colSpan={6} className="px-4 py-8 text-mist">
                  Ranking available free agents…
                </td>
              </tr>
            ) : rows.length === 0 ? (
              <tr>
                <td colSpan={6} className="px-4 py-8 text-mist">
                  No unowned players with a projection yet.
                </td>
              </tr>
            ) : (
              rows.map((w) => (
                <tr key={w.player_id} className="hover:bg-canvas/70">
                  <td className="px-4 py-3 font-medium">{w.name}</td>
                  <td className="px-2 py-3 text-mist">{w.position}</td>
                  <td className="hidden px-2 py-3 text-mist sm:table-cell">
                    {w.reason ?? "—"}
                    {w.drop ? ` · drop ${w.drop.name}` : ""}
                  </td>
                  <td className="px-2 py-3 text-right tabular-nums">
                    {(w.projected_points ?? 0).toFixed(1)}
                  </td>
                  <td className="px-2 py-3 text-right tabular-nums">{w.ros_vor.toFixed(1)}</td>
                  <td className="px-4 py-3 text-right tabular-nums text-accent">${w.faab_bid}</td>
                </tr>
              ))
            )}
          </tbody>
        </table>
      </div>
    </AppShell>
  );
}
