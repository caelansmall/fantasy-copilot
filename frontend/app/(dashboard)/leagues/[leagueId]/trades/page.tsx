"use client";

import { FormEvent, useMemo, useState } from "react";
import { useMutation, useQuery } from "@tanstack/react-query";
import { useParams } from "next/navigation";
import { AppShell } from "@/components/AppShell";
import { GradeBadge } from "@/components/GradeBadge";
import { MetaPill, PageHeader } from "@/components/PageHeader";
import {
  analyzeTrade,
  generateEvenTrades,
  getRoster,
  getTradeBoard,
  listTeams,
  type EvenTradeCandidate,
  type TradeMarket,
  type TradeTilt,
} from "@/lib/api-client";

export default function TradesPage() {
  const params = useParams<{ leagueId: string }>();
  const leagueId = params.leagueId;
  const [giveIds, setGiveIds] = useState<string[]>([]);
  const [receiveIds, setReceiveIds] = useState<string[]>([]);
  const [counterpartyId, setCounterpartyId] = useState<string>("");
  const [suggestions, setSuggestions] = useState<EvenTradeCandidate[]>([]);
  const [sources, setSources] = useState<string[]>([]);
  const [offset, setOffset] = useState(0);
  const [anchor, setAnchor] = useState<string>("");

  const teams = useQuery({
    queryKey: ["teams", leagueId],
    queryFn: () => listTeams(leagueId),
  });
  const board = useQuery({
    queryKey: ["trade-board", leagueId],
    queryFn: () => getTradeBoard(leagueId),
  });
  const myTeamId =
    teams.data?.find((t) => t.is_yours)?.id ??
    teams.data?.find((t) => t.user_id)?.id ??
    teams.data?.[0]?.id ??
    null;

  const myRoster = useQuery({
    queryKey: ["roster", leagueId, myTeamId],
    queryFn: () => getRoster(leagueId, myTeamId!),
    enabled: !!myTeamId,
  });

  const theirRoster = useQuery({
    queryKey: ["roster", leagueId, counterpartyId],
    queryFn: () => getRoster(leagueId, counterpartyId),
    enabled: !!counterpartyId,
  });

  const analysis = useMutation({
    mutationFn: () =>
      analyzeTrade(leagueId, {
        team_id: myTeamId!,
        counterparty_team_id: counterpartyId || undefined,
        give_player_ids: giveIds,
        receive_player_ids: receiveIds,
      }),
  });

  const generate = useMutation({
    mutationFn: (nextOffset: number) => {
      const parsed = parseAnchor(anchor);
      return generateEvenTrades(leagueId, myTeamId!, {
        limit: 4,
        offset: nextOffset,
        anchor_player_id: parsed.playerId,
        anchor_team_id: parsed.teamId,
      });
    },
    onSuccess: (data, nextOffset) => {
      setSuggestions(data.candidates);
      setSources(data.sources ?? []);
      setOffset(nextOffset + data.candidates.length);
    },
  });

  const otherTeams = useMemo(
    () => (teams.data ?? []).filter((t) => t.id !== myTeamId),
    [teams.data, myTeamId],
  );

  function toggle(list: string[], id: string, set: (v: string[]) => void) {
    set(list.includes(id) ? list.filter((x) => x !== id) : [...list, id]);
  }

  function onSubmit(e: FormEvent) {
    e.preventDefault();
    analysis.mutate();
  }

  function useDeal(cand: EvenTradeCandidate) {
    setCounterpartyId(cand.partner_team_id);
    setGiveIds(cand.give.map((p) => p.player_id));
    setReceiveIds(cand.receive.map((p) => p.player_id));
  }

  function runGenerate() {
    setOffset(0);
    generate.mutate(0);
  }

  return (
    <AppShell leagueId={leagueId}>
      <PageHeader
        title="Trades"
        subtitle="Closest two-way deals, 4 at a time. Value is blended from multiple ranking sources."
        meta={
          sources.length ? (
            <>
              {sources.map((s) => (
                <MetaPill key={s}>{s}</MetaPill>
              ))}
            </>
          ) : (
            <MetaPill>Sleeper · FFC · ESPN · League</MetaPill>
          )
        }
      />

      <section className="mt-6 rounded-xl border border-line bg-surface/90 p-4">
        <p className="label-caps">Build around</p>
        <div className="mt-3 flex flex-wrap items-end gap-3">
          <label className="min-w-[16rem] flex-1">
            <span className="sr-only">Player or team</span>
            <select
              className="input-field"
              value={anchor}
              onChange={(e) => {
                setAnchor(e.target.value);
                setOffset(0);
              }}
            >
              <option value="">Any even deal</option>
              <optgroup label="Teams">
                {(board.data?.teams ?? otherTeams.map((t) => ({ team_id: t.id, team_name: t.name })))
                  .filter((t) => t.team_id !== myTeamId)
                  .map((t) => (
                    <option key={t.team_id} value={`team:${t.team_id}`}>
                      {t.team_name}
                    </option>
                  ))}
              </optgroup>
              <optgroup label="Players">
                {(board.data?.players ?? []).map((p) => (
                  <option key={p.player_id} value={`player:${p.player_id}`}>
                    {p.name} · {p.position} · {p.team_name}
                  </option>
                ))}
              </optgroup>
            </select>
          </label>
          <button
            type="button"
            className="btn-primary"
            disabled={!myTeamId || generate.isPending}
            onClick={runGenerate}
          >
            {generate.isPending ? "Finding even deals…" : "Generate Recommended Trades"}
          </button>
        </div>
      </section>

      {generate.isError ? (
        <p className="mt-4 text-sm text-danger">{(generate.error as Error).message}</p>
      ) : null}

      {suggestions.length ? (
        <section className="mt-8">
          <h2 className="font-display text-lg font-semibold text-ink">Even recommendations</h2>
          <div className="mt-4 grid gap-4 lg:grid-cols-2">
            {suggestions.map((cand) => (
              <article
                key={`${cand.partner_team_id}-${cand.give.map((p) => p.player_id).join(",")}-${cand.receive.map((p) => p.player_id).join(",")}`}
                className="rounded-xl border border-line bg-surface/90 p-4"
              >
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <p className="font-medium text-ink">vs {cand.partner_name}</p>
                  <div className="flex flex-wrap gap-2">
                    <MetaPill>
                      {Math.round((cand.value_even ?? cand.even_score) * 100)}% even
                    </MetaPill>
                    <MetaPill>{cand.kind}</MetaPill>
                  </div>
                </div>
                <div className="mt-3 flex flex-wrap gap-2">
                  <GradeBadge label="You" grade={cand.your_trade_grade} />
                  <GradeBadge label="Them" grade={cand.their_trade_grade} />
                </div>
                <TradeTiltMeter cand={cand} />
                <div className="mt-3 grid gap-3 text-sm sm:grid-cols-2">
                  <PlayerSide title="You give" rows={cand.give} />
                  <PlayerSide title="You get" rows={cand.receive} />
                </div>
                <button
                  type="button"
                  className="mt-3 rounded-md border border-line px-3 py-1.5 text-sm font-medium text-ink hover:bg-canvas"
                  onClick={() => useDeal(cand)}
                >
                  Use this deal
                </button>
              </article>
            ))}
          </div>
        </section>
      ) : generate.isSuccess ? (
        <div className="mt-6 rounded-xl border border-line bg-surface/90 px-4 py-4 text-sm text-mist">
          No close deals for that selection. Try another player or team.
        </div>
      ) : null}

      <form onSubmit={onSubmit} className="mt-10 space-y-8">
        <h2 className="font-display text-lg font-semibold text-ink">Analyze a deal</h2>
        <label className="block text-sm uppercase tracking-[0.14em] text-mist">
          Counterparty
          <select
            className="input-field mt-2 max-w-md"
            value={counterpartyId}
            onChange={(e) => {
              setCounterpartyId(e.target.value);
              setReceiveIds([]);
            }}
          >
            <option value="">Select team (optional)</option>
            {otherTeams.map((t) => (
              <option key={t.id} value={t.id}>
                {t.name}
              </option>
            ))}
          </select>
        </label>

        <div className="grid gap-8 md:grid-cols-2">
          <PlayerPickList
            title="You give"
            players={myRoster.data?.players ?? []}
            selected={giveIds}
            onToggle={(id) => toggle(giveIds, id, setGiveIds)}
          />
          <PlayerPickList
            title="You receive"
            players={theirRoster.data?.players ?? myRoster.data?.players ?? []}
            selected={receiveIds}
            onToggle={(id) => toggle(receiveIds, id, setReceiveIds)}
          />
        </div>

        <button
          type="submit"
          disabled={!myTeamId || analysis.isPending}
          className="rounded bg-accent px-5 py-2 font-medium text-white disabled:opacity-60"
        >
          {analysis.isPending ? "Analyzing…" : "Analyze trade"}
        </button>
      </form>

      {analysis.data ? (
        <div className="mt-10 border-t border-line pt-6">
          <p className="font-display text-2xl text-accent">{analysis.data.verdict}</p>
          <div className="mt-3 flex flex-wrap gap-2">
            <MetaPill>Diff {analysis.data.differential}</MetaPill>
            <MetaPill>Give {analysis.data.your_give_value}</MetaPill>
            <MetaPill>Get {analysis.data.your_receive_value}</MetaPill>
          </div>
        </div>
      ) : null}
      {analysis.isError ? (
        <p className="mt-4 text-sm text-warn">{(analysis.error as Error).message}</p>
      ) : null}
    </AppShell>
  );
}

function parseAnchor(value: string): { playerId?: string; teamId?: string } {
  if (value.startsWith("player:")) return { playerId: value.slice(7) };
  if (value.startsWith("team:")) return { teamId: value.slice(5) };
  return {};
}

function signed(n: number, digits = 1) {
  const abs = Math.abs(n).toFixed(digits);
  if (n > 0.04) return `+${abs}`;
  if (n < -0.04) return `−${abs}`;
  return abs;
}

function fallbackTilt(cand: EvenTradeCandidate): TradeTilt {
  const weekly = cand.your_weekly_delta;
  const denom = Math.max(Math.abs(weekly), 1);
  const lean = Math.max(-1, Math.min(1, weekly / (denom + 8)));
  const side = Math.abs(weekly) < 0.4 ? "even" : weekly > 0 ? "you" : "them";
  return {
    side,
    lean,
    pct: Math.round(Math.abs(lean) * 1000) / 10,
    weekly_pts: weekly,
    give_pts: 0,
    recv_pts: 0,
  };
}

function TradeTiltMeter({ cand }: { cand: EvenTradeCandidate }) {
  const tilt = cand.tilt ?? fallbackTilt(cand);
  const marker = Math.max(8, Math.min(92, 50 + tilt.lean * 42));
  const headline =
    tilt.side === "even"
      ? "Essentially even"
      : tilt.side === "you"
        ? `Tilts toward you · ${tilt.pct}%`
        : `Tilts toward them · ${tilt.pct}%`;
  const tone =
    tilt.side === "you" ? "text-accent" : tilt.side === "them" ? "text-warn" : "text-ink";
  const parts = [`${signed(tilt.weekly_pts)} pts/wk`];
  if (tilt.market != null) parts.push(`${signed(tilt.market, 0)} consensus`);
  if (tilt.give_pts || tilt.recv_pts) {
    parts.push(`you give ${tilt.give_pts.toFixed(1)} / get ${tilt.recv_pts.toFixed(1)}`);
  }

  return (
    <div className="mt-3 rounded-lg border border-line bg-canvas/60 px-3 py-2.5">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <p className={`text-sm font-semibold ${tone}`}>{headline}</p>
        <p className="text-xs tabular-nums text-mist">{parts.join(" · ")}</p>
      </div>
      <div className="mt-2 flex items-center gap-2 text-[11px] uppercase tracking-[0.12em] text-mist">
        <span>You</span>
        <div className="relative h-2 flex-1 overflow-hidden rounded-full bg-line/80">
          <div className="absolute inset-y-0 left-1/2 w-px bg-ink/25" />
          <div
            className={`absolute top-1/2 h-3 w-3 -translate-x-1/2 -translate-y-1/2 rounded-full border-2 ${
              tilt.side === "you"
                ? "border-accent bg-accent"
                : tilt.side === "them"
                  ? "border-warn bg-warn"
                  : "border-ink bg-surface"
            }`}
            style={{ left: `${marker}%` }}
          />
        </div>
        <span>Them</span>
      </div>
    </div>
  );
}

function sourceChips(market?: TradeMarket) {
  if (!market?.sources) return [];
  const chips: string[] = [];
  if (market.sources.sleeper_rank != null) chips.push(`Sleeper #${market.sources.sleeper_rank}`);
  if (market.sources.ffc_adp != null) chips.push(`FFC ${market.sources.ffc_adp}`);
  if (market.sources.espn_rank != null) chips.push(`ESPN #${market.sources.espn_rank}`);
  if (market.sources.league_proj != null) chips.push(`${market.sources.league_proj} proj`);
  return chips;
}

function PlayerSide({
  title,
  rows,
}: {
  title: string;
  rows: EvenTradeCandidate["give"];
}) {
  return (
    <div>
      <p className="label-caps">{title}</p>
      <ul className="mt-1 space-y-2">
        {rows.map((p) => (
          <li key={p.player_id}>
            <p className="font-medium text-ink">
              {p.name} <span className="font-normal text-mist">{p.position}</span>
            </p>
            <div className="mt-1 flex flex-wrap gap-1">
              {sourceChips(p.market).map((c) => (
                <span
                  key={c}
                  className="rounded border border-line bg-canvas px-1.5 py-0.5 text-[11px] text-mist"
                >
                  {c}
                </span>
              ))}
            </div>
          </li>
        ))}
      </ul>
    </div>
  );
}

function PlayerPickList({
  title,
  players,
  selected,
  onToggle,
}: {
  title: string;
  players: Array<{
    player_id: string;
    full_name: string;
    position: string;
    projected_points: number;
    grade?: string | null;
  }>;
  selected: string[];
  onToggle: (id: string) => void;
}) {
  return (
    <div>
      <h2 className="text-sm uppercase tracking-[0.14em] text-mist">{title}</h2>
      <ul className="mt-3 max-h-80 space-y-1 overflow-auto border border-line p-2">
        {players.map((p) => (
          <li key={p.player_id}>
            <label className="flex cursor-pointer items-center gap-3 px-2 py-1.5 hover:bg-canvas/80">
              <input
                type="checkbox"
                checked={selected.includes(p.player_id)}
                onChange={() => onToggle(p.player_id)}
              />
              <span className="flex-1">
                {p.full_name} <span className="text-mist">{p.position}</span>
              </span>
              {p.grade ? <GradeBadge grade={p.grade} compact /> : null}
              <span className="tabular-nums text-mist">{p.projected_points.toFixed(1)}</span>
            </label>
          </li>
        ))}
        {players.length === 0 ? (
          <li className="px-2 py-4 text-sm text-mist">No players loaded.</li>
        ) : null}
      </ul>
    </div>
  );
}
