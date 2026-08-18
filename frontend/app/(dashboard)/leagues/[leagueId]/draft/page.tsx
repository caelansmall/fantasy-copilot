"use client";

import { useMemo, useState } from "react";
import { useMutation, useQuery } from "@tanstack/react-query";
import { useParams } from "next/navigation";
import { AppShell } from "@/components/AppShell";
import { MetaPill, PageHeader } from "@/components/PageHeader";
import { useDraftSocket } from "@/hooks/useDraftSocket";
import {
  DraftRecommendation,
  getDraftRecommendations,
  listTeams,
  logRecommendationSignal,
  openDraftSession,
} from "@/lib/api-client";

export default function DraftPage() {
  const params = useParams<{ leagueId: string }>();
  const leagueId = params.leagueId;
  const [sessionId, setSessionId] = useState<string | null>(null);
  const [mode, setMode] = useState<"live" | "practice">("practice");
  const [recent, setRecent] = useState<string[]>([]);
  const [drafted, setDrafted] = useState<string[]>([]);
  const [localPicks, setLocalPicks] = useState<
    Array<{ pick_no: number; player_name: string; position: string }>
  >([]);

  const teams = useQuery({
    queryKey: ["teams", leagueId],
    queryFn: () => listTeams(leagueId),
  });
  const teamId =
    teams.data?.find((t) => t.is_yours)?.id ??
    teams.data?.find((t) => t.user_id)?.id ??
    teams.data?.[0]?.id ??
    null;

  const open = useMutation({
    mutationFn: (m: "sleeper" | "manual") =>
      openDraftSession(leagueId, { mode: m, type: "redraft" }),
    onSuccess: (snap) => {
      setSessionId(snap.session_id);
      setMode(snap.platform === "sleeper" ? "live" : "practice");
      setDrafted(
        snap.picks.map((p) => p.player_id).filter((x): x is string => !!x),
      );
      setRecent(
        snap.picks
          .map((p) => p.position)
          .filter((x): x is string => !!x)
          .slice(-8),
      );
      setLocalPicks(
        snap.picks.map((p) => ({
          pick_no: p.pick_no,
          player_name: p.player_name || "—",
          position: p.position || "",
        })),
      );
    },
  });

  const live = useDraftSocket(sessionId, teamId, !!sessionId && mode === "live");

  const picks = useMemo(() => {
    const fromSnap = (live.snapshot?.picks as Array<Record<string, unknown>>) || [];
    if (mode === "live" && fromSnap.length) return fromSnap;
    return localPicks.map((p) => ({
      pick_no: p.pick_no,
      player_name: p.player_name,
      position: p.position,
      team_name: "You",
    }));
  }, [live.snapshot, localPicks, mode]);

  const recQuery = useQuery({
    queryKey: ["draft-rec", leagueId, teamId, sessionId, recent, drafted, mode],
    queryFn: () =>
      getDraftRecommendations(leagueId, {
        team_id: teamId!,
        session_id: sessionId || undefined,
        recent_pick_positions: recent,
        drafted_player_ids: drafted,
      }),
    enabled: !!teamId && (mode === "practice" || !live.recommendation),
    refetchInterval: mode === "live" && sessionId ? 8000 : false,
  });

  const rec = (live.recommendation as DraftRecommendation | null) || recQuery.data;

  const pickTop = useMutation({
    mutationFn: async () => {
      const top = rec?.best_available?.[0];
      if (!top || !teamId) return;
      const pickNo = drafted.length + 1;
      setDrafted((d) => [...d, top.player_id]);
      setRecent((r) => [...r, top.position].slice(-8));
      setLocalPicks((p) => [
        ...p,
        { pick_no: pickNo, player_name: top.name, position: top.position },
      ]);
      await logRecommendationSignal(leagueId, {
        engine: "draft_assistant",
        accepted: true,
        payload: { player_id: top.player_id, name: top.name },
      }).catch(() => undefined);
    },
  });

  return (
    <AppShell leagueId={leagueId}>
      <PageHeader
        title="Draft board"
        subtitle={
          rec?.summary ??
          "Open a Sleeper draft room for live picks, or practice offline with VOR recommendations."
        }
        meta={
          <>
            <MetaPill>{mode === "live" ? "Live Sleeper" : "Practice"}</MetaPill>
            {sessionId ? (
              <MetaPill>
                {live.connected ? "WS connected" : "WS idle"} · {picks.length} picks
              </MetaPill>
            ) : null}
            {rec?.positional_run ? (
              <MetaPill>
                Run: {rec.positional_run.position} (
                {Math.round(rec.positional_run.share * 100)}%)
              </MetaPill>
            ) : null}
          </>
        }
        actions={
          <>
            <button
              type="button"
              className="btn-primary"
              disabled={open.isPending}
              onClick={() => open.mutate("sleeper")}
            >
              {open.isPending ? "Opening…" : "Join Sleeper draft"}
            </button>
            <button
              type="button"
              className="btn-ghost"
              disabled={open.isPending}
              onClick={() => open.mutate("manual")}
            >
              Practice board
            </button>
          </>
        }
      />

      {open.isError ? (
        <p className="mt-4 text-sm text-danger">{(open.error as Error).message}</p>
      ) : null}

      {(rec?.tier_warnings ?? []).map((w) => (
        <p key={w.position} className="mt-3 text-sm text-accent">
          {w.message}
        </p>
      ))}

      <div className="mt-8 grid gap-6 lg:grid-cols-[1.1fr_0.9fr]">
        <section className="panel p-4">
          <div className="flex items-center justify-between gap-3">
            <h2 className="font-display text-lg font-semibold">Pick feed</h2>
            {mode === "live" && sessionId ? (
              <button
                type="button"
                className="btn-ghost py-1.5 text-xs"
                onClick={() => live.send({ type: "sync" })}
              >
                Sync now
              </button>
            ) : null}
          </div>
          <ul className="mt-3 max-h-[28rem] space-y-1 overflow-auto text-sm">
            {picks.length === 0 ? (
              <li className="py-6 text-mist">
                No picks yet. Join a live Sleeper draft or simulate picks in practice mode.
              </li>
            ) : (
              picks.map((p) => (
                <li
                  key={String(p.pick_no)}
                  className="flex items-center justify-between gap-2 border-b border-line py-2"
                >
                  <span className="tabular-nums text-mist">#{String(p.pick_no)}</span>
                  <span className="flex-1 font-medium text-ink">
                    {String(p.player_name || "—")}
                    {p.position ? (
                      <span className="ml-2 text-xs text-mist">{String(p.position)}</span>
                    ) : null}
                  </span>
                  <span className="text-mist">{String(p.team_name || "")}</span>
                </li>
              ))
            )}
          </ul>
        </section>

        <section className="panel p-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h2 className="font-display text-lg font-semibold">Best available</h2>
            <button
              type="button"
              onClick={() => pickTop.mutate()}
              className="btn-primary py-1.5 text-xs"
              disabled={!rec?.best_available?.[0]}
            >
              Take #1 (practice)
            </button>
          </div>
          <table className="mt-3 w-full text-left text-sm">
            <thead className="text-mist">
              <tr>
                <th className="py-2 font-medium">Player</th>
                <th className="font-medium">Pos</th>
                <th className="text-right font-medium">VOR</th>
                <th className="text-right font-medium">Score</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-line">
              {(rec?.best_available ?? []).map((p) => (
                <tr key={p.player_id}>
                  <td className="py-2.5 font-medium">{p.name}</td>
                  <td>{p.position}</td>
                  <td className="text-right tabular-nums">{p.vor.toFixed(1)}</td>
                  <td className="text-right tabular-nums text-accent">{p.score.toFixed(1)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </section>
      </div>
    </AppShell>
  );
}
