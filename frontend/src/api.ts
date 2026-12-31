import type {
  EndgameStepResult,
  EvaluateMoveResult,
  GamePatch,
  GameRecord,
  HealthInfo,
  ImportJob,
  InsightsResponse,
  LibraryQueryParams,
  MastersResponse,
  OpeningPositionResponse,
  PaginatedGamesResponse,
  RemoteGamePreview,
  Settings,
  StudiesResponse,
  SubtreeResponse,
} from "./types";

async function req<T>(url: string, init?: RequestInit): Promise<T> {
  const res = await fetch(url, {
    headers: { "Content-Type": "application/json", ...(init?.headers || {}) },
    ...init,
  });
  if (!res.ok) {
    let detail = `Request failed (${res.status})`;
    try {
      const data = await res.json();
      if (data?.detail) detail = String(data.detail);
    } catch {
      // ignore
    }
    throw new Error(detail);
  }
  return res.json() as Promise<T>;
}

export const api = {
  health: () => req<HealthInfo>("/api/health"),
  getSettings: () => req<Settings>("/api/settings"),
  updateSettings: (patch: Partial<Settings>) =>
    req<Settings>("/api/settings", { method: "PUT", body: JSON.stringify(patch) }),

  listGames: (params?: LibraryQueryParams) => {
    const q = new URLSearchParams();
    if (params) {
      Object.entries(params).forEach(([k, v]) => {
        if (v !== undefined && v !== null && v !== "" && v !== "all") {
          q.set(k, String(v));
        }
      });
    }
    const qs = q.toString();
    return req<PaginatedGamesResponse>(`/api/games${qs ? `?${qs}` : ""}`);
  },
  analyzeFiltered: (params: LibraryQueryParams & { limit?: number; preset?: string }) =>
    req<{ queued: string[]; count: number }>("/api/games/analyze-filtered", {
      method: "POST",
      body: JSON.stringify(params),
    }),
  bulkUpdateGames: (body: {
    game_ids: string[];
    environment?: "online" | "otb";
    is_starred?: boolean;
    add_tag?: string;
    remove_tag?: string;
  }) =>
    req<{ updated: number }>("/api/games/bulk-update", {
      method: "POST",
      body: JSON.stringify(body),
    }),
  bulkDeleteGames: (game_ids: string[]) =>
    req<{ deleted: number }>("/api/games/bulk-delete", {
      method: "POST",
      body: JSON.stringify({ game_ids }),
    }),
  exportPgn: (game_ids: string[]) =>
    req<{ pgn: string; count: number }>("/api/games/export-pgn", {
      method: "POST",
      body: JSON.stringify({ game_ids }),
    }),
  exportAnnotatedPgn: (id: string) =>
    req<{ pgn: string; filename: string }>(`/api/games/${encodeURIComponent(id)}/export-pgn`),
  deleteBatch: (game_ids: string[]) =>
    req<{ deleted: number; game_ids: string[] }>("/api/games/delete-batch", {
      method: "POST",
      body: JSON.stringify({ game_ids }),
    }),
  getGame: (id: string) => req<GameRecord>(`/api/games/${encodeURIComponent(id)}`),
  patchGame: (id: string, patch: GamePatch) =>
    req<GameRecord>(`/api/games/${encodeURIComponent(id)}`, {
      method: "PATCH",
      body: JSON.stringify(patch),
    }),
  deleteGame: (id: string) => req<{ deleted: boolean }>(`/api/games/${encodeURIComponent(id)}`, { method: "DELETE" }),

  importPgn: (pgn: string, auto_analyze = true, preset?: string, environment?: string) =>
    req<{ game_ids: string[]; created: number; total: number }>("/api/import/pgn", {
      method: "POST",
      body: JSON.stringify({ pgn, auto_analyze, preset, environment }),
    }),
  importSample: (auto_analyze = true, preset?: string) =>
    req<{ game_ids: string[]; created: number }>("/api/import/sample", {
      method: "POST",
      body: JSON.stringify({ auto_analyze, preset }),
    }),
  previewChesscom: (username: string, limit = 30) =>
    req<RemoteGamePreview[]>(`/api/import/chesscom/${encodeURIComponent(username)}?limit=${limit}`),
  previewLichess: (username: string, limit = 30) =>
    req<RemoteGamePreview[]>(`/api/import/lichess/${encodeURIComponent(username)}?limit=${limit}`),
  importBatch: (games: RemoteGamePreview[], auto_analyze = true, preset?: string) =>
    req<{ game_ids: string[]; created: number }>("/api/import/batch", {
      method: "POST",
      body: JSON.stringify({ games, auto_analyze, preset }),
    }),
  startBulkImport: (params: {
    source: "chesscom" | "lichess";
    username: string;
    since_date?: string | null;
    until_date?: string | null;
    time_classes?: string[];
    rated_filter?: "all" | "rated" | "casual";
    min_moves?: number;
    color?: "both" | "white" | "black";
    auto_analyze_limit?: number;
    preset?: string;
  }) =>
    req<{ job_id: string }>("/api/import/bulk", {
      method: "POST",
      body: JSON.stringify(params),
    }),
  listImportJobs: () => req<ImportJob[]>("/api/import/jobs"),
  cancelImportJob: (jobId: string) =>
    req<{ cancelled: boolean }>(`/api/import/jobs/${encodeURIComponent(jobId)}/cancel`, {
      method: "POST",
    }),

  analyzeGame: (id: string, preset?: string, custom_depth?: number) =>
    req<{ queued: boolean }>(`/api/games/${encodeURIComponent(id)}/analyze`, {
      method: "POST",
      body: JSON.stringify({ preset, custom_depth }),
    }),
  analyzeBatch: (game_ids: string[], preset?: string, custom_depth?: number) =>
    req<{ queued: string[] }>("/api/games/analyze-batch", {
      method: "POST",
      body: JSON.stringify({ game_ids, preset, custom_depth }),
    }),
  cancelAnalysis: (id: string) =>
    req<{ cancelled: boolean }>(`/api/games/${encodeURIComponent(id)}/cancel`, { method: "POST" }),

  evaluateMove: (fen: string, uci: string, depth = 16) =>
    req<EvaluateMoveResult>("/api/engine/evaluate-move", {
      method: "POST",
      body: JSON.stringify({ fen, uci, depth }),
    }),

  getInsights: (params?: { player?: string; color?: string; time_class?: string; environment?: string; limit?: number }) => {
    const q = new URLSearchParams();
    if (params?.player) q.set("player", params.player);
    if (params?.color) q.set("color", params.color);
    if (params?.time_class) q.set("time_class", params.time_class);
    if (params?.environment) q.set("environment", params.environment);
    if (params?.limit) q.set("limit", String(params.limit));
    const qs = q.toString();
    return req<InsightsResponse>(`/api/insights${qs ? `?${qs}` : ""}`);
  },

  getOpeningPosition: (params: {
    fen?: string;
    position_key?: string;
    player?: string;
    perspective?: string;
    environment?: string;
    time_class?: string;
    date_from?: string;
    date_to?: string;
  }) => {
    const q = new URLSearchParams();
    Object.entries(params).forEach(([k, v]) => {
      if (v !== undefined && v !== null && v !== "" && v !== "all") q.set(k, String(v));
    });
    return req<OpeningPositionResponse>(`/api/openings/position?${q.toString()}`);
  },
  getOpeningSubtree: (params: {
    fen?: string;
    position_key?: string;
    max_depth?: number;
    min_games?: number;
    max_nodes?: number;
    player?: string;
    perspective?: string;
    environment?: string;
    time_class?: string;
    date_from?: string;
    date_to?: string;
  }) => {
    const q = new URLSearchParams();
    Object.entries(params).forEach(([k, v]) => {
      if (v !== undefined && v !== null && v !== "" && v !== "all") q.set(k, String(v));
    });
    return req<SubtreeResponse>(`/api/openings/subtree?${q.toString()}`);
  },
  getOpeningMasters: (fen: string) =>
    req<MastersResponse>(`/api/openings/masters?fen=${encodeURIComponent(fen)}`),

  recordPuzzleAttempt: (game_id: string, ply: number, solved: boolean) =>
    req<{ solved: boolean; attempts: number }>(`/api/puzzles/${encodeURIComponent(game_id)}/${ply}/attempt`, {
      method: "POST",
      body: JSON.stringify({ solved }),
    }),

  getStudies: (params?: {
    player?: string;
    color?: string;
    environment?: string;
    time_class?: string;
    due_only?: boolean;
  }) => {
    const q = new URLSearchParams();
    if (params) {
      Object.entries(params).forEach(([k, v]) => {
        if (v !== undefined && v !== null && v !== "" && v !== "all") {
          q.set(k, String(v));
        }
      });
    }
    const qs = q.toString();
    return req<StudiesResponse>(`/api/studies${qs ? `?${qs}` : ""}`);
  },
  recordStudyReview: (body: {
    game_id: string;
    ply: number;
    outcome: "clean" | "retry" | "fail";
    card_type: "opening" | "endgame" | "tactic";
    position_key?: string;
  }) =>
    req<{ solved: boolean; interval_days: number; ease_factor: number; next_review_at: string }>(
      "/api/studies/review",
      { method: "POST", body: JSON.stringify(body) }
    ),
  endgameStep: (body: {
    fen: string;
    user_uci: string;
    objective: "convert" | "defend";
    difficulty?: "club" | "strong" | "max";
    moves_played?: number;
  }) =>
    req<EndgameStepResult>("/api/studies/endgame/step", {
      method: "POST",
      body: JSON.stringify(body),
    }),
  endgameHint: (fen: string) =>
    req<{ best_uci: string | null; best_san: string | null; source: string }>(
      "/api/studies/endgame/hint",
      { method: "POST", body: JSON.stringify({ fen }) }
    ),
  checkOpeningMove: (body: { fen: string; user_uci: string; expected_uci?: string }) =>
    req<{ verdict: string; win_drop: number; best_uci?: string; best_san?: string }>(
      "/api/studies/opening/check",
      { method: "POST", body: JSON.stringify(body) }
    ),
};

export function wsUrl(path: string): string {
  const proto = window.location.protocol === "https:" ? "wss:" : "ws:";
  return `${proto}//${window.location.host}${path}`;
}
