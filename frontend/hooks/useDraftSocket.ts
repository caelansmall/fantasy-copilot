"use client";

import { useEffect, useRef, useState } from "react";

export type DraftPickEvent = {
  type: string;
  pick_no?: number;
  team_id?: string;
  team_name?: string;
  player_id?: string;
  player_name?: string;
  position?: string;
  payload?: unknown;
};

function wsBase(): string {
  if (typeof window === "undefined") return "";
  const env = process.env.NEXT_PUBLIC_WS_URL;
  if (env) return env.replace(/\/$/, "");
  // Direct to API host — Next rewrites do not proxy WebSockets reliably
  const proto = window.location.protocol === "https:" ? "wss" : "ws";
  return `${proto}://${window.location.hostname}:8000`;
}

export function useDraftSocket(
  sessionId: string | null,
  teamId: string | null,
  enabled: boolean,
) {
  const [connected, setConnected] = useState(false);
  const [lastEvent, setLastEvent] = useState<DraftPickEvent | null>(null);
  const [snapshot, setSnapshot] = useState<Record<string, unknown> | null>(null);
  const [recommendation, setRecommendation] = useState<Record<string, unknown> | null>(
    null,
  );
  const wsRef = useRef<WebSocket | null>(null);

  useEffect(() => {
    if (!enabled || !sessionId) return;
    const token = localStorage.getItem("access_token");
    if (!token) return;

    const qs = new URLSearchParams({ token });
    if (teamId) qs.set("team_id", teamId);
    const url = `${wsBase()}/api/v1/draft/${sessionId}/ws?${qs.toString()}`;
    const ws = new WebSocket(url);
    wsRef.current = ws;

    ws.onopen = () => setConnected(true);
    ws.onclose = () => setConnected(false);
    ws.onerror = () => setConnected(false);
    ws.onmessage = (ev) => {
      try {
        const msg = JSON.parse(ev.data) as DraftPickEvent;
        setLastEvent(msg);
        if (msg.type === "snapshot" && msg.payload && typeof msg.payload === "object") {
          setSnapshot(msg.payload as Record<string, unknown>);
        }
        if (msg.type === "recommendation" && msg.payload && typeof msg.payload === "object") {
          setRecommendation(msg.payload as Record<string, unknown>);
        }
        if (msg.type === "pick" && msg.pick_no) {
          setSnapshot((prev) => {
            if (!prev) return prev;
            const picks = Array.isArray(prev.picks) ? [...prev.picks] : [];
            picks.push({
              pick_no: msg.pick_no,
              team_id: msg.team_id,
              team_name: msg.team_name,
              player_id: msg.player_id,
              player_name: msg.player_name,
              position: msg.position,
            });
            return { ...prev, picks };
          });
        }
      } catch {
        // ignore malformed
      }
    };

    const ping = window.setInterval(() => {
      if (ws.readyState === WebSocket.OPEN) {
        ws.send(JSON.stringify({ type: "ping" }));
      }
    }, 15000);

    return () => {
      window.clearInterval(ping);
      ws.close();
      wsRef.current = null;
    };
  }, [sessionId, teamId, enabled]);

  function send(msg: Record<string, unknown>) {
    if (wsRef.current?.readyState === WebSocket.OPEN) {
      wsRef.current.send(JSON.stringify(msg));
    }
  }

  return { connected, lastEvent, snapshot, recommendation, send };
}
