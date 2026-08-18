// Empty string = same-origin (Next.js rewrites proxy to the backend).
// Override with NEXT_PUBLIC_API_URL only when calling the API directly.
const API_URL = process.env.NEXT_PUBLIC_API_URL ?? "";

export type TokenPair = {
  access_token: string;
  refresh_token: string;
  token_type: string;
};

function authHeaders(): HeadersInit {
  if (typeof window === "undefined") return {};
  const token = localStorage.getItem("access_token");
  return token ? { Authorization: `Bearer ${token}` } : {};
}

function storeTokens(tokens: TokenPair) {
  localStorage.setItem("access_token", tokens.access_token);
  localStorage.setItem("refresh_token", tokens.refresh_token);
}

function clearSession() {
  localStorage.removeItem("access_token");
  localStorage.removeItem("refresh_token");
}

let refreshInFlight: Promise<boolean> | null = null;

async function tryRefresh(): Promise<boolean> {
  if (typeof window === "undefined") return false;
  const refresh = localStorage.getItem("refresh_token");
  if (!refresh) return false;
  const res = await fetch(`${API_URL}/api/v1/auth/refresh`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ refresh_token: refresh }),
  });
  if (!res.ok) return false;
  storeTokens((await res.json()) as TokenPair);
  return true;
}

function redirectToLogin() {
  clearSession();
  if (typeof window !== "undefined" && window.location.pathname !== "/login") {
    window.location.href = "/login";
  }
}

function formatError(status: number, body: string): string {
  try {
    const parsed = JSON.parse(body) as {
      detail?: string | Array<{ msg?: string; loc?: unknown[] }>;
    };
    if (typeof parsed.detail === "string") return parsed.detail;
    if (Array.isArray(parsed.detail)) {
      return parsed.detail
        .map((d) => d.msg || JSON.stringify(d))
        .join("; ");
    }
  } catch {
    // fall through
  }
  return body || `Request failed: ${status}`;
}

export async function apiFetch<T>(
  path: string,
  init: RequestInit = {},
): Promise<T> {
  const headers = {
    "Content-Type": "application/json",
    ...authHeaders(),
    ...(init.headers ?? {}),
  };
  const res = await fetch(`${API_URL}${path}`, { ...init, headers });
  const skipRefresh = path.includes("/auth/");
  if (res.status === 401 && !skipRefresh) {
    if (!refreshInFlight) {
      refreshInFlight = tryRefresh().finally(() => {
        refreshInFlight = null;
      });
    }
    const refreshed = await refreshInFlight;
    if (refreshed) {
      const retryHeaders = {
        "Content-Type": "application/json",
        ...authHeaders(),
        ...(init.headers ?? {}),
      };
      const retry = await fetch(`${API_URL}${path}`, { ...init, headers: retryHeaders });
      if (retry.ok) return retry.json() as Promise<T>;
    }
    redirectToLogin();
    throw new Error("Session expired. Sign in again.");
  }
  if (!res.ok) {
    const detail = await res.text();
    throw new Error(formatError(res.status, detail));
  }
  return res.json() as Promise<T>;
}

export async function login(email: string, password: string): Promise<TokenPair> {
  const tokens = await apiFetch<TokenPair>("/api/v1/auth/login", {
    method: "POST",
    body: JSON.stringify({ email, password }),
  });
  storeTokens(tokens);
  return tokens;
}

export async function register(email: string, password: string): Promise<TokenPair> {
  const tokens = await apiFetch<TokenPair>("/api/v1/auth/register", {
    method: "POST",
    body: JSON.stringify({ email, password }),
  });
  storeTokens(tokens);
  return tokens;
}

export type LeagueSummary = {
  id: string;
  platform: string;
  external_id: string;
  name: string;
  format: string;
  config_version_id: string | null;
  your_team_id?: string | null;
  your_team_name?: string | null;
  scoring_label?: string | null;
  is_demo?: boolean;
};

export type LeagueConnectResponse = LeagueSummary & {
  sync: {
    message?: string;
    your_team_id?: string | null;
    your_team_name?: string | null;
    teams_synced?: number;
    players_named?: number;
    players_unnamed?: number;
    matched_by_username?: boolean;
    scoring_label?: string;
    week?: number;
    season?: number;
  };
};

export type TeamSummary = {
  id: string;
  name: string;
  external_id?: string;
  user_id: string | null;
  is_yours?: boolean;
};

export async function listLeagues() {
  return apiFetch<LeagueSummary[]>("/api/v1/leagues");
}

export async function connectLeague(
  platform: string,
  external_id_or_url: string,
  sleeper_username?: string,
) {
  return apiFetch<LeagueConnectResponse>("/api/v1/leagues/connect", {
    method: "POST",
    body: JSON.stringify({
      platform,
      external_id_or_url,
      sleeper_username: sleeper_username || null,
    }),
  });
}

export async function claimTeam(leagueId: string, teamId: string) {
  return apiFetch<LeagueSummary>(`/api/v1/leagues/${leagueId}/claim-team`, {
    method: "POST",
    body: JSON.stringify({ team_id: teamId }),
  });
}

export type RosterResponse = {
  team_id: string;
  week: number;
  season: number;
  config_version_id: string;
  players: Array<{
    player_id: string;
    full_name: string;
    position: string;
    slot: string;
    status: string | null;
    bye_week: number | null;
    projected_points: number;
    grade?: string | null;
    asset_score?: number | null;
  }>;
};

export async function getRoster(leagueId: string, teamId: string) {
  return apiFetch<RosterResponse>(`/api/v1/leagues/${leagueId}/teams/${teamId}/roster`);
}

export async function getAnalysis(leagueId: string, teamId: string) {
  return apiFetch<{
    config_version_id: string;
    summary: string;
    grades: Record<
      string,
      { grade: string; starter_vor: number; bench_vor: number; mode?: string }
    >;
    bye_collisions: unknown[];
    injury_flags: unknown[];
  }>(`/api/v1/leagues/${leagueId}/teams/${teamId}/analysis`);
}

export async function optimizeLineup(
  leagueId: string,
  teamId: string,
  mode: "expected_value" | "floor" | "ceiling",
) {
  return apiFetch<{
    config_version_id: string;
    summary: string;
    lineup: Record<
      string,
      Array<{ player_id: string; name: string; position?: string; projected_points: number }>
    >;
    next_best: Record<string, unknown>;
    unused?: Array<{
      player_id: string;
      name: string;
      position: string;
      projected_points?: number;
    }>;
    expected_points: number;
    mode: string;
    week?: number | null;
    current_points?: number | null;
    optimized_points?: number | null;
    changes?: Array<{
      action: string;
      reason: string;
      delta: number;
      start?: {
        player_id: string;
        name: string;
        position: string;
        slot?: string;
        projected_points: number;
      } | null;
      sit?: {
        player_id: string;
        name: string;
        position: string;
        slot?: string;
        projected_points: number;
      } | null;
    }>;
  }>(`/api/v1/leagues/${leagueId}/teams/${teamId}/lineup/optimize?mode=${mode}`);
}

export async function listTeams(leagueId: string) {
  return apiFetch<TeamSummary[]>(`/api/v1/leagues/${leagueId}/teams`);
}

export async function analyzeTrade(
  leagueId: string,
  body: {
    team_id: string;
    counterparty_team_id?: string;
    give_player_ids: string[];
    receive_player_ids: string[];
    give_pick_rounds?: number[];
    receive_pick_rounds?: number[];
  },
) {
  return apiFetch<{
    config_version_id: string;
    summary: string;
    verdict: string;
    differential: number;
    your_give_value: number;
    your_receive_value: number;
    rationale: string;
    mode: string;
  }>(`/api/v1/leagues/${leagueId}/trades/analyze`, {
    method: "POST",
    body: JSON.stringify(body),
  });
}

export type TradeMarket = {
  value: number;
  sources: {
    sleeper_rank?: number;
    ffc_adp?: number;
    espn_rank?: number;
    league_proj?: number;
  };
  source_count: number;
};

export type TradeTilt = {
  side: "you" | "them" | "even";
  lean: number;
  pct: number;
  weekly_pts: number;
  market?: number | null;
  give_pts: number;
  recv_pts: number;
  give_market?: number | null;
  recv_market?: number | null;
};

export type EvenTradeCandidate = {
  kind: string;
  partner_team_id: string;
  partner_name: string;
  compatibility: number;
  even_score: number;
  value_even?: number;
  your_trade_grade: string;
  their_trade_grade: string;
  your_weekly_delta: number;
  their_weekly_delta: number;
  tilt?: TradeTilt;
  why: string;
  give: Array<{
    player_id: string;
    name: string;
    position: string;
    projected_points: number;
    market?: TradeMarket;
  }>;
  receive: Array<{
    player_id: string;
    name: string;
    position: string;
    projected_points: number;
    market?: TradeMarket;
  }>;
};

export type TradeBoardPlayer = {
  player_id: string;
  name: string;
  position: string;
  team_id: string;
  team_name: string;
  projected_points: number;
};

export async function getTradeBoard(leagueId: string) {
  return apiFetch<{
    teams: Array<{ team_id: string; team_name: string }>;
    players: TradeBoardPlayer[];
  }>(`/api/v1/leagues/${leagueId}/trade-board`);
}

export async function generateEvenTrades(
  leagueId: string,
  teamId: string,
  opts?: {
    limit?: number;
    offset?: number;
    anchor_player_id?: string;
    anchor_team_id?: string;
  },
) {
  const limit = opts?.limit ?? 4;
  const offset = opts?.offset ?? 0;
  const params = new URLSearchParams({
    team_id: teamId,
    limit: String(limit),
    offset: String(offset),
  });
  if (opts?.anchor_player_id) params.set("anchor_player_id", opts.anchor_player_id);
  if (opts?.anchor_team_id) params.set("anchor_team_id", opts.anchor_team_id);
  return apiFetch<{
    config_version_id: string;
    candidates: EvenTradeCandidate[];
    total_even: number;
    offset: number;
    limit: number;
    sources?: string[];
  }>(`/api/v1/leagues/${leagueId}/trades/generate?${params.toString()}`, {
    method: "POST",
  });
}

export async function getWaiverRecommendations(leagueId: string, teamId: string) {
  return apiFetch<{
    config_version_id: string;
    summary: string;
    remaining_faab: number;
    weeks_remaining: number;
    recommendations: Array<{
      player_id: string;
      name: string;
      position: string;
      projected_points?: number;
      ros_vor: number;
      roster_fit_multiplier: number;
      faab_bid: number;
      score: number;
      reason?: string;
      drop?: { player_id: string; name: string; position: string } | null;
    }>;
    suggested_moves?: Array<{
      add: {
        player_id: string;
        name: string;
        position: string;
        projected_points?: number;
      };
      drop: {
        player_id: string;
        name: string;
        position: string;
        projected_points?: number;
      } | null;
      reason: string;
      reason_code: string;
      faab_bid: number;
    }>;
  }>(`/api/v1/leagues/${leagueId}/teams/${teamId}/waivers/recommendations`);
}

export async function sendChatMessage(
  leagueId: string,
  message: string,
  teamId?: string,
) {
  return apiFetch<{
    content: string;
    config_version_id: string;
    tool_calls: Array<{ name: string; input: unknown; result: unknown }>;
  }>(`/api/v1/chat/${leagueId}/message`, {
    method: "POST",
    body: JSON.stringify({ message, team_id: teamId }),
  });
}

export async function getChatHistory(leagueId: string) {
  return apiFetch<{
    messages: Array<{
      id: string;
      role: string;
      content: string;
      tool_calls_json: unknown;
      created_at: string;
    }>;
  }>(`/api/v1/chat/${leagueId}/history`);
}

export async function getChampionshipOdds(leagueId: string, teamId: string) {
  return apiFetch<{
    status: string;
    config_version_id: string;
    summary?: string;
    playoff_probability?: number;
    championship_probability?: number;
    seed_distribution?: Record<string, number>;
    sensitivity?: Record<string, unknown>;
    job_id?: string;
    n_simulations?: number;
    league_size?: number;
    playoff_teams?: number;
    current_week?: number;
    regular_season_weeks?: number;
    your_projected_score?: number | null;
    schedule_note?: string;
  }>(`/api/v1/leagues/${leagueId}/teams/${teamId}/simulate/championship?n=2000`);
}

export type DraftRecommendation = {
  config_version_id: string;
  summary: string;
  best_available: Array<{
    player_id: string;
    name: string;
    position: string;
    vor: number;
    score: number;
  }>;
  positional_run: { position: string; share: number; window: number } | null;
  tier_warnings: Array<{ position: string; message: string }>;
  drafted_count?: number;
};

export async function getDraftRecommendations(
  leagueId: string,
  body: {
    team_id: string;
    session_id?: string;
    recent_pick_positions?: string[];
    drafted_player_ids?: string[];
  },
) {
  return apiFetch<DraftRecommendation>(`/api/v1/leagues/${leagueId}/draft/recommend`, {
    method: "POST",
    body: JSON.stringify(body),
  });
}

export type DraftSessionSnapshot = {
  session_id: string;
  league_id: string;
  platform: string;
  external_draft_id: string | null;
  state: string;
  type: string;
  picks: Array<{
    pick_no: number;
    team_id: string;
    team_name: string | null;
    player_id: string | null;
    player_name: string | null;
    position: string | null;
  }>;
  ws_path: string;
};

export async function openDraftSession(
  leagueId: string,
  body: { mode: "sleeper" | "manual"; draft_id?: string; type?: string },
) {
  return apiFetch<DraftSessionSnapshot>(`/api/v1/leagues/${leagueId}/draft/sessions`, {
    method: "POST",
    body: JSON.stringify(body),
  });
}

export async function getDraftSession(leagueId: string, sessionId: string) {
  return apiFetch<DraftSessionSnapshot>(
    `/api/v1/leagues/${leagueId}/draft/sessions/${sessionId}`,
  );
}

export async function logRecommendationSignal(
  leagueId: string,
  body: { engine: string; accepted: boolean; payload?: Record<string, unknown> },
) {
  return apiFetch<{ id: string; logged: boolean }>(
    `/api/v1/leagues/${leagueId}/signals`,
    {
      method: "POST",
      body: JSON.stringify(body),
    },
  );
}

export type NextMove = {
  id: string;
  type: string;
  priority: number;
  score: number;
  confidence: number;
  title: string;
  summary: string;
  explanation: string | null;
  structured_payload: Record<string, unknown>;
  status: string;
  href: string;
  expires_at: string | null;
};

export async function listRecommendations(leagueId: string, refresh = false) {
  const q = refresh ? "?refresh=true" : "";
  return apiFetch<{
    config_version_id: string;
    team_id: string;
    team_name: string;
    count: number;
    recommendations: NextMove[];
  }>(`/api/v1/leagues/${leagueId}/recommendations${q}`);
}

export async function refreshRecommendations(leagueId: string) {
  return apiFetch<{ count: number; recommendations: NextMove[] }>(
    `/api/v1/leagues/${leagueId}/recommendations/refresh`,
    { method: "POST" },
  );
}

export async function dismissRecommendation(leagueId: string, recId: string) {
  return apiFetch<{ id: string; status: string }>(
    `/api/v1/leagues/${leagueId}/recommendations/${recId}/dismiss`,
    { method: "POST", body: JSON.stringify({}) },
  );
}

export async function actionRecommendation(leagueId: string, recId: string) {
  return apiFetch<{ id: string; status: string }>(
    `/api/v1/leagues/${leagueId}/recommendations/${recId}/action`,
    { method: "POST", body: JSON.stringify({}) },
  );
}

export async function getTeamNeeds(leagueId: string, teamId: string) {
  return apiFetch<{
    analysis: {
      primary_need: string | null;
      primary_surplus: string | null;
      weekly_projection: number;
      grades: Record<string, string>;
      needs: string[];
      surplus: string[];
    };
    trade_partners: Array<{
      team_id: string;
      team_name: string;
      score: number;
      user_need: string | null;
      partner_surplus: string | null;
    }>;
  }>(`/api/v1/leagues/${leagueId}/teams/${teamId}/needs`);
}
