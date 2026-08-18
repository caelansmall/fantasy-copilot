"use client";

import { FormEvent, useEffect, useRef, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useParams } from "next/navigation";
import { AppShell } from "@/components/AppShell";
import { getChatHistory, listTeams, sendChatMessage } from "@/lib/api-client";

export default function ChatPage() {
  const params = useParams<{ leagueId: string }>();
  const leagueId = params.leagueId;
  const [text, setText] = useState("should I start CeeDee Lamb or Tyreek Hill?");
  const bottomRef = useRef<HTMLDivElement>(null);
  const qc = useQueryClient();

  const teams = useQuery({
    queryKey: ["teams", leagueId],
    queryFn: () => listTeams(leagueId),
  });
  const teamId =
    teams.data?.find((t) => t.user_id)?.id ?? teams.data?.[0]?.id ?? null;

  const history = useQuery({
    queryKey: ["chat", leagueId],
    queryFn: () => getChatHistory(leagueId),
  });

  const send = useMutation({
    mutationFn: () => sendChatMessage(leagueId, text, teamId ?? undefined),
    onSuccess: () => {
      setText("");
      qc.invalidateQueries({ queryKey: ["chat", leagueId] });
    },
  });

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [history.data, send.data]);

  function onSubmit(e: FormEvent) {
    e.preventDefault();
    if (!text.trim()) return;
    send.mutate();
  }

  const messages = history.data?.messages ?? [];

  return (
    <AppShell leagueId={leagueId}>
      <section className="flex min-h-[70vh] flex-col">
        <h1 className="font-display text-4xl">AI Chat</h1>
        <p className="mt-2 text-mist">
          Answers are grounded in this league&apos;s scoring via tool calls — not guesses.
        </p>

        <div className="mt-8 flex-1 space-y-4 overflow-auto border border-line p-4">
          {messages.map((m) => (
            <div
              key={m.id}
              className={`max-w-[85%] rounded px-3 py-2 text-sm ${
                m.role === "user"
                  ? "ml-auto bg-accentSoft text-ink"
                  : "bg-surface text-ink/90"
              }`}
            >
              <div className="mb-1 text-[10px] uppercase tracking-[0.14em] text-mist">
                {m.role}
              </div>
              <div className="whitespace-pre-wrap">{m.content}</div>
            </div>
          ))}
          {send.data && !messages.some((m) => m.content === send.data.content) ? (
            <div className="max-w-[85%] rounded bg-surface px-3 py-2 text-sm text-ink/90">
              <div className="mb-1 text-[10px] uppercase tracking-[0.14em] text-mist">
                assistant
              </div>
              <div className="whitespace-pre-wrap">{send.data.content}</div>
              {send.data.tool_calls?.length ? (
                <p className="mt-2 text-xs text-accent">
                  Tools: {send.data.tool_calls.map((t) => t.name).join(", ")}
                </p>
              ) : null}
            </div>
          ) : null}
          <div ref={bottomRef} />
        </div>

        <form onSubmit={onSubmit} className="mt-4 flex gap-3">
          <input
            className="input-field flex-1"
            value={text}
            onChange={(e) => setText(e.target.value)}
            placeholder="Ask about lineups, start/sit, waivers, trades…"
          />
          <button
            type="submit"
            disabled={send.isPending}
            className="rounded bg-accent px-5 py-2 font-medium text-white disabled:opacity-60"
          >
            Send
          </button>
        </form>
        {send.isError ? (
          <p className="mt-2 text-sm text-warn">{(send.error as Error).message}</p>
        ) : null}
      </section>
    </AppShell>
  );
}
