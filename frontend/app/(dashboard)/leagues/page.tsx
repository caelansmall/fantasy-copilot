"use client";

import { FormEvent, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { AppShell } from "@/components/AppShell";
import { MetaPill, PageHeader } from "@/components/PageHeader";
import { connectLeague, listLeagues } from "@/lib/api-client";

const SYNC_STEPS = [
  "Fetching league settings & scoring",
  "Downloading NFL player names (first sync can take ~30s)",
  "Importing rosters and claiming your team",
];

export default function LeaguesPage() {
  const qc = useQueryClient();
  const router = useRouter();
  const [externalId, setExternalId] = useState("");
  const [username, setUsername] = useState("");
  const [syncNote, setSyncNote] = useState<string | null>(null);
  const leagues = useQuery({ queryKey: ["leagues"], queryFn: listLeagues });
  const connect = useMutation({
    mutationFn: () => connectLeague("sleeper", externalId, username || undefined),
    onSuccess: (data) => {
      setExternalId("");
      setSyncNote(data.sync?.message ?? `Connected ${data.name}`);
      qc.invalidateQueries({ queryKey: ["leagues"] });
      router.push(`/leagues/${data.id}`);
    },
  });

  function onConnect(e: FormEvent) {
    e.preventDefault();
    setSyncNote(null);
    connect.mutate();
  }

  const demoLeagues = (leagues.data ?? []).filter((lg) => lg.is_demo || lg.platform === "manual");
  const liveLeagues = (leagues.data ?? []).filter((lg) => !(lg.is_demo || lg.platform === "manual"));

  return (
    <AppShell>
      <PageHeader
        title="Leagues"
        subtitle="Demo leagues are for exploring tools. Connect Sleeper to analyze your real roster with real player names."
      />

      <section className="panel mt-8 p-5 sm:p-6 animate-rise-delayed">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div>
            <p className="label-caps">Connect Sleeper</p>
            <h2 className="mt-1 font-display text-xl font-semibold text-ink">
              Import a real league
            </h2>
            <p className="mt-1 max-w-xl text-sm text-mist">
              Paste your league ID or URL, plus your Sleeper username so we attach the correct team.
              First sync downloads the NFL player directory — that&apos;s what fills in names.
            </p>
          </div>
          <MetaPill>Sleeper only for now</MetaPill>
        </div>

        <form onSubmit={onConnect} className="mt-6 grid gap-3 sm:grid-cols-[1.2fr_0.8fr_auto]">
          <label className="block">
            <span className="label-caps">League ID or URL</span>
            <input
              className="input-field mt-1.5"
              placeholder="https://sleeper.app/leagues/…"
              value={externalId}
              onChange={(e) => setExternalId(e.target.value)}
              required
              disabled={connect.isPending}
            />
          </label>
          <label className="block">
            <span className="label-caps">Your Sleeper username</span>
            <input
              className="input-field mt-1.5"
              placeholder="@username"
              value={username}
              onChange={(e) => setUsername(e.target.value)}
              disabled={connect.isPending}
            />
          </label>
          <div className="flex items-end">
            <button type="submit" disabled={connect.isPending} className="btn-primary w-full sm:w-auto">
              {connect.isPending ? "Syncing…" : "Connect"}
            </button>
          </div>
        </form>

        {connect.isPending ? (
          <div className="mt-5 rounded-lg border border-accent/20 bg-accentSoft/50 p-4">
            <div className="h-1 origin-left rounded-full bg-accent animate-pulse-bar" />
            <ol className="mt-3 space-y-1.5 text-sm text-ink/80">
              {SYNC_STEPS.map((step, i) => (
                <li key={step} className="flex gap-2">
                  <span className="font-mono text-xs text-accent">{i + 1}</span>
                  {step}
                </li>
              ))}
            </ol>
            <p className="mt-2 text-xs text-mist">
              Keep this tab open — large player file download is normal on first connect.
            </p>
          </div>
        ) : null}

        {connect.isError ? (
          <p className="mt-3 text-sm text-danger">{(connect.error as Error).message}</p>
        ) : null}
        {syncNote ? <p className="mt-3 text-sm text-accent">{syncNote}</p> : null}
      </section>

      <LeagueGroup
        title="Your Sleeper leagues"
        empty="No live leagues yet — connect one above."
        leagues={liveLeagues}
        loading={leagues.isLoading}
      />

      <LeagueGroup
        title="Demo leagues"
        hint="Seeded sample data for trying tools without Sleeper."
        empty="No demo leagues. Run the seed script if you expected them."
        leagues={demoLeagues}
        loading={leagues.isLoading}
      />
    </AppShell>
  );
}

function LeagueGroup({
  title,
  hint,
  empty,
  leagues,
  loading,
}: {
  title: string;
  hint?: string;
  empty: string;
  leagues: Array<{
    id: string;
    name: string;
    platform: string;
    format: string;
    scoring_label?: string | null;
    your_team_name?: string | null;
    is_demo?: boolean;
  }>;
  loading: boolean;
}) {
  return (
    <section className="mt-10 animate-rise-delayed">
      <div className="mb-3 flex items-end justify-between gap-3">
        <div>
          <h2 className="font-display text-lg font-semibold text-ink">{title}</h2>
          {hint ? <p className="text-sm text-mist">{hint}</p> : null}
        </div>
        <span className="text-xs text-mist">{leagues.length}</span>
      </div>
      <ul className="divide-y divide-line overflow-hidden rounded-xl border border-line bg-surface/90">
        {loading ? (
          <li className="px-4 py-8 text-sm text-mist">Loading leagues…</li>
        ) : leagues.length === 0 ? (
          <li className="px-4 py-8 text-sm text-mist">{empty}</li>
        ) : (
          leagues.map((lg) => (
            <li
              key={lg.id}
              className="flex flex-wrap items-center justify-between gap-3 px-4 py-4 transition hover:bg-canvas/70"
            >
              <div className="min-w-0">
                <p className="font-display text-lg font-semibold text-ink">{lg.name}</p>
                <div className="mt-1.5 flex flex-wrap gap-2">
                  <MetaPill>{lg.is_demo || lg.platform === "manual" ? "Demo" : "Sleeper"}</MetaPill>
                  <MetaPill>{lg.format}</MetaPill>
                  {lg.scoring_label ? <MetaPill>{lg.scoring_label}</MetaPill> : null}
                  {lg.your_team_name ? <MetaPill>You: {lg.your_team_name}</MetaPill> : null}
                </div>
              </div>
              <Link
                href={`/leagues/${lg.id}`}
                className="btn-primary no-underline"
              >
                Next moves
              </Link>
            </li>
          ))
        )}
      </ul>
    </section>
  );
}
