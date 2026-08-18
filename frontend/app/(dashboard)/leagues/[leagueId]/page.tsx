"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { useParams } from "next/navigation";
import { useState } from "react";
import { AppShell } from "@/components/AppShell";
import { GradeBadge } from "@/components/GradeBadge";
import { MetaPill, PageHeader } from "@/components/PageHeader";
import {
  actionRecommendation,
  dismissRecommendation,
  getTeamNeeds,
  listLeagues,
  listRecommendations,
  listTeams,
  refreshRecommendations,
  type NextMove,
} from "@/lib/api-client";

const TYPE_LABEL: Record<string, string> = {
  trade: "Trade",
  waiver: "Waiver",
  lineup: "Lineup",
  strategy: "Strategy",
  roster: "Roster",
};

type GradeMap = Record<string, string>;

function asRecord(value: unknown): Record<string, unknown> {
  return value && typeof value === "object" ? (value as Record<string, unknown>) : {};
}

function NeedCard({
  label,
  position,
  grade,
  empty,
}: {
  label: string;
  position?: string | null;
  grade?: string;
  empty: string;
}) {
  return (
    <div className="rounded-xl border border-line bg-surface/90 px-4 py-3">
      <p className="label-caps">{label}</p>
      {position ? (
        <div className="mt-2 flex items-center gap-2">
          <span className="font-display text-2xl font-semibold text-ink">{position}</span>
          {grade ? <GradeBadge grade={grade} /> : null}
        </div>
      ) : (
        <p className="mt-2 text-sm text-mist">{empty}</p>
      )}
    </div>
  );
}

function asStringMap(value: unknown): GradeMap {
  const rec = asRecord(value);
  const out: GradeMap = {};
  for (const [k, v] of Object.entries(rec)) {
    if (typeof v === "string") out[k] = v;
  }
  return out;
}

export default function NextBestMovesPage() {
  const params = useParams<{ leagueId: string }>();
  const leagueId = params.leagueId;
  const qc = useQueryClient();
  const [openId, setOpenId] = useState<string | null>(null);

  const leagues = useQuery({ queryKey: ["leagues"], queryFn: listLeagues });
  const league = leagues.data?.find((l) => l.id === leagueId);
  const teams = useQuery({
    queryKey: ["teams", leagueId],
    queryFn: () => listTeams(leagueId),
  });
  const teamId =
    teams.data?.find((t) => t.is_yours)?.id ??
    teams.data?.find((t) => t.user_id)?.id ??
    null;

  const recs = useQuery({
    queryKey: ["recommendations", leagueId],
    queryFn: () => listRecommendations(leagueId),
  });
  const needs = useQuery({
    queryKey: ["needs", leagueId, teamId],
    queryFn: () => getTeamNeeds(leagueId, teamId!),
    enabled: !!teamId,
  });

  const refresh = useMutation({
    mutationFn: () => refreshRecommendations(leagueId),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["recommendations", leagueId] }),
  });
  const dismiss = useMutation({
    mutationFn: (id: string) => dismissRecommendation(leagueId, id),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["recommendations", leagueId] }),
  });
  const acted = useMutation({
    mutationFn: (id: string) => actionRecommendation(leagueId, id),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["recommendations", leagueId] }),
  });

  const analysis = needs.data?.analysis;
  const moves = (recs.data?.recommendations ?? []).filter((m) => m.type !== "strategy");

  return (
    <AppShell leagueId={leagueId} leagueName={league?.name}>
      <PageHeader
        title="Your next best moves"
        subtitle="Ranked actions for this roster."
        meta={
          <>
            {analysis?.weekly_projection != null ? (
              <MetaPill>Lineup {analysis.weekly_projection.toFixed(1)} pts</MetaPill>
            ) : null}
            {league?.scoring_label ? <MetaPill>{league.scoring_label}</MetaPill> : null}
            {league?.format ? <MetaPill>{league.format}</MetaPill> : null}
          </>
        }
        actions={
          <button
            type="button"
            className="btn-primary"
            disabled={refresh.isPending}
            onClick={() => refresh.mutate()}
          >
            {refresh.isPending ? "Recalculating…" : "Refresh analysis"}
          </button>
        }
      />

      {analysis?.grades ? (
        <section className="mt-6">
          <p className="label-caps">
            Positional grades
            {league?.format === "dynasty" ? " · dynasty" : " · this season"}
          </p>
          <div className="mt-2 flex flex-wrap gap-2">
            {Object.entries(analysis.grades).map(([pos, grade]) => (
              <GradeBadge key={pos} label={pos} grade={grade} />
            ))}
          </div>
          <div className="mt-4 grid gap-3 sm:grid-cols-2">
            <NeedCard
              label="Primary need"
              position={analysis.primary_need}
              grade={
                analysis.primary_need
                  ? analysis.grades[analysis.primary_need]
                  : undefined
              }
              empty="Grades still loading"
            />
            <NeedCard
              label="Surplus"
              position={analysis.primary_surplus}
              grade={
                analysis.primary_surplus
                  ? analysis.grades[analysis.primary_surplus]
                  : undefined
              }
              empty="No surplus to shop"
            />
          </div>
        </section>
      ) : null}

      {recs.isError ? (
        <p className="mt-4 text-sm text-danger">{(recs.error as Error).message}</p>
      ) : null}

      <div className="mt-8 space-y-4">
        {recs.isLoading ? (
          <div className="panel p-6 text-mist">Analyzing your league…</div>
        ) : null}
        {recs.isSuccess && moves.length === 0 ? (
          <div className="panel p-6 text-mist">
            No active recommendations. Refresh after projections or roster sync.
          </div>
        ) : null}
        {moves.map((move, idx) => (
          <MoveCard
            key={move.id}
            move={move}
            index={idx + 1}
            expanded={openId === move.id}
            onToggle={() => setOpenId(openId === move.id ? null : move.id)}
            onDismiss={() => dismiss.mutate(move.id)}
            onAction={() => acted.mutate(move.id)}
            busy={dismiss.isPending || acted.isPending}
          />
        ))}
      </div>

      {needs.data?.trade_partners?.length ? (
        <section className="mt-10">
          <h2 className="font-display text-lg font-semibold">Best trade partners</h2>
          <div className="mt-3 grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
            {needs.data.trade_partners.slice(0, 6).map((p) => (
              <div key={p.team_id} className="rounded-xl border border-line bg-surface/90 px-4 py-3">
                <p className="font-medium text-ink">{p.team_name}</p>
                <div className="mt-2 flex flex-wrap gap-1.5">
                  <MetaPill>{Math.round(p.score * 100)}% match</MetaPill>
                  {p.partner_surplus ? <MetaPill>They have {p.partner_surplus}</MetaPill> : null}
                  {p.user_need ? <MetaPill>You need {p.user_need}</MetaPill> : null}
                </div>
              </div>
            ))}
          </div>
        </section>
      ) : null}
    </AppShell>
  );
}

function MoveCard({
  move,
  index,
  expanded,
  onToggle,
  onDismiss,
  onAction,
  busy,
}: {
  move: NextMove;
  index: number;
  expanded: boolean;
  onToggle: () => void;
  onDismiss: () => void;
  onAction: () => void;
  busy: boolean;
}) {
  const payload = asRecord(move.structured_payload);
  const impact = asRecord(payload.impact);
  const why = typeof payload.why === "string" ? payload.why : null;

  return (
    <article className="panel p-5">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-center gap-2">
            <span className="font-mono text-xs text-mist">{index}</span>
            <MetaPill>{TYPE_LABEL[move.type] || move.type}</MetaPill>
            <MetaPill>Score {move.score.toFixed(0)}</MetaPill>
            <MetaPill>{Math.round(move.confidence * 100)}% conf</MetaPill>
          </div>
          <h2 className="mt-2 font-display text-xl font-semibold text-ink">{move.title}</h2>
          <p className="mt-1 text-sm text-mist">{move.summary}</p>
          <ImpactPills impact={impact} />
        </div>
        <div className="flex flex-wrap gap-2">
          <button type="button" className="btn-ghost py-1.5 text-xs" onClick={onToggle}>
            {expanded ? "Hide details" : "Full analysis"}
          </button>
          <Link href={move.href} className="btn-primary py-1.5 text-xs no-underline">
            Open tool
          </Link>
        </div>
      </div>

      {move.type === "trade" ? <TradeBody payload={payload} /> : null}
      {move.type === "waiver" ? <WaiverBody payload={payload} /> : null}
      {move.type === "lineup" ? <LineupBody payload={payload} /> : null}
      {move.type === "strategy" ? <StrategyBody payload={payload} /> : null}

      {why ? (
        <div className="mt-4">
          <MetaPill>{why}</MetaPill>
        </div>
      ) : null}

      {expanded ? (
        <div className="mt-4 border-t border-line pt-4 text-sm">
          <p className="text-ink">{move.explanation || "No explanation stored."}</p>
          <div className="mt-4 flex gap-2">
            <button
              type="button"
              className="btn-primary py-1.5 text-xs"
              disabled={busy}
              onClick={onAction}
            >
              I acted on this
            </button>
            <button
              type="button"
              className="btn-ghost py-1.5 text-xs"
              disabled={busy}
              onClick={onDismiss}
            >
              Dismiss
            </button>
          </div>
        </div>
      ) : null}
    </article>
  );
}

function playerRows(value: unknown): Array<{
  name: string;
  position?: string;
  projected_points?: number;
}> {
  if (!Array.isArray(value)) return [];
  return value.map((row) => {
    if (typeof row === "string") return { name: row };
    const rec = asRecord(row);
    return {
      name: String(rec.name ?? rec.full_name ?? "Player"),
      position: typeof rec.position === "string" ? rec.position : undefined,
      projected_points:
        typeof rec.projected_points === "number" ? rec.projected_points : undefined,
    };
  });
}

function TradeBody({ payload }: { payload: Record<string, unknown> }) {
  const trade = asRecord(payload.trade);
  const you = asRecord(payload.you);
  const partner = asRecord(payload.partner);
  const give = playerRows(
    Array.isArray(trade.give_players) && trade.give_players.length
      ? trade.give_players
      : trade.give,
  );
  const recv = playerRows(
    Array.isArray(trade.receive_players) && trade.receive_players.length
      ? trade.receive_players
      : trade.receive,
  );
  const yourGrade = String(you.trade_grade || payload.your_trade_grade || "");
  const theirGrade = String(partner.trade_grade || payload.their_trade_grade || "");
  const yourGrades = asStringMap(you.grades);
  const theirGrades = asStringMap(partner.grades);
  const partnerName = String(partner.team_name || trade.partner_name || "Other team");

  return (
    <div className="mt-4 grid gap-3 md:grid-cols-2">
      <div className="rounded-lg border border-line bg-canvas/50 p-3">
        <div className="flex items-center justify-between gap-2">
          <p className="label-caps">You give</p>
          {yourGrade ? <GradeBadge label="Your grade" grade={yourGrade} /> : null}
        </div>
        <PlayerList rows={give} empty="No players listed" />
        {typeof you.weekly_delta === "number" ? (
          <p className="mt-2 text-xs text-mist">
            Lineup {you.weekly_delta >= 0 ? "+" : ""}
            {you.weekly_delta.toFixed(1)} pts/wk
            {typeof you.weekly_before === "number" && typeof you.weekly_after === "number"
              ? ` (${you.weekly_before.toFixed(1)} → ${you.weekly_after.toFixed(1)})`
              : ""}
          </p>
        ) : null}
        {Object.keys(yourGrades).length ? (
          <div className="mt-2 flex flex-wrap gap-1">
            {Object.entries(yourGrades).map(([pos, g]) => (
              <GradeBadge key={pos} label={pos} grade={g} />
            ))}
          </div>
        ) : null}
      </div>
      <div className="rounded-lg border border-line bg-canvas/50 p-3">
        <div className="flex items-center justify-between gap-2">
          <p className="label-caps">You get · {partnerName}</p>
          {theirGrade ? <GradeBadge label="Their grade" grade={theirGrade} /> : null}
        </div>
        <PlayerList rows={recv} empty="No players listed" />
        {typeof partner.weekly_delta === "number" ? (
          <p className="mt-2 text-xs text-mist">
            Their lineup {partner.weekly_delta >= 0 ? "+" : ""}
            {partner.weekly_delta.toFixed(1)} pts/wk
          </p>
        ) : null}
        {partner.need || partner.surplus ? (
          <p className="mt-1 text-xs text-mist">
            They need {String(partner.need || "—")}
            {partner.surplus ? ` · surplus ${String(partner.surplus)}` : ""}
          </p>
        ) : null}
        {Object.keys(theirGrades).length ? (
          <div className="mt-2 flex flex-wrap gap-1">
            {Object.entries(theirGrades).map(([pos, g]) => (
              <GradeBadge key={pos} label={pos} grade={g} />
            ))}
          </div>
        ) : null}
      </div>
    </div>
  );
}

function WaiverBody({ payload }: { payload: Record<string, unknown> }) {
  const w = asRecord(payload.waiver);
  const pts = typeof w.projected_points === "number" ? w.projected_points : null;
  return (
    <div className="mt-4 rounded-lg border border-line bg-canvas/50 p-3 text-sm">
      <p>
        Claim <strong>{String(w.claim || "free agent")}</strong>
        {w.position ? ` (${String(w.position)})` : ""}
        {pts != null ? ` · ${pts.toFixed(1)} proj pts` : ""}
        {w.drop ? ` · drop ${String(w.drop)}` : ""}
        {w.faab_bid != null ? ` · FAAB $${String(w.faab_bid)}` : ""}
      </p>
    </div>
  );
}

function LineupBody({ payload }: { payload: Record<string, unknown> }) {
  const lu = asRecord(payload.lineup);
  const startPts = typeof lu.start_points === "number" ? lu.start_points : null;
  const benchPts = typeof lu.bench_points === "number" ? lu.bench_points : null;
  return (
    <div className="mt-4 grid gap-3 sm:grid-cols-2">
      <div className="rounded-lg border border-accent/30 bg-accentSoft/40 p-3 text-sm">
        <p className="label-caps">Start</p>
        <p className="mt-1 font-medium">
          {String(lu.start || "—")}
          {lu.start_position ? ` · ${String(lu.start_position)}` : ""}
        </p>
        {startPts != null ? <p className="text-mist">{startPts.toFixed(1)} proj</p> : null}
      </div>
      <div className="rounded-lg border border-line bg-canvas/50 p-3 text-sm">
        <p className="label-caps">Sit</p>
        <p className="mt-1 font-medium">
          {String(lu.bench || "—")}
          {lu.bench_position ? ` · ${String(lu.bench_position)}` : ""}
        </p>
        {benchPts != null ? <p className="text-mist">{benchPts.toFixed(1)} proj</p> : null}
      </div>
    </div>
  );
}

function StrategyBody({ payload }: { payload: Record<string, unknown> }) {
  const roster = asRecord(payload.roster);
  const grades = asStringMap(roster.grades);
  if (!Object.keys(grades).length) return null;
  return (
    <div className="mt-4 flex flex-wrap gap-1">
      {Object.entries(grades).map(([pos, g]) => (
        <GradeBadge key={pos} label={pos} grade={g} />
      ))}
    </div>
  );
}

function PlayerList({
  rows,
  empty,
}: {
  rows: Array<{ name: string; position?: string; projected_points?: number }>;
  empty: string;
}) {
  if (!rows.length) return <p className="mt-2 text-sm text-mist">{empty}</p>;
  return (
    <ul className="mt-2 space-y-1.5">
      {rows.map((p) => (
        <li key={p.name} className="flex items-baseline justify-between gap-3 text-sm">
          <span>
            <span className="font-medium">{p.name}</span>
            {p.position ? <span className="ml-1.5 text-mist">{p.position}</span> : null}
          </span>
          {p.projected_points != null ? (
            <span className="tabular-nums text-mist">{p.projected_points.toFixed(1)}</span>
          ) : null}
        </li>
      ))}
    </ul>
  );
}

function ImpactPills({ impact }: { impact: Record<string, unknown> }) {
  const pills: string[] = [];
  if (typeof impact.weekly_points === "number") {
    pills.push(
      `${impact.weekly_points >= 0 ? "+" : ""}${impact.weekly_points.toFixed(1)} pts/wk`,
    );
  }
  if (typeof impact.playoff_probability === "number") {
    const n = impact.playoff_probability * 100;
    pills.push(`${n >= 0 ? "+" : ""}${n.toFixed(1)}% playoff`);
  }
  if (typeof impact.championship_probability === "number") {
    const n = impact.championship_probability * 100;
    pills.push(`${n >= 0 ? "+" : ""}${n.toFixed(1)}% champ`);
  }
  if (!pills.length) return null;
  return (
    <div className="mt-2 flex flex-wrap gap-2">
      {pills.map((p) => (
        <MetaPill key={p}>{p}</MetaPill>
      ))}
    </div>
  );
}
