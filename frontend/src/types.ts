export type Classification =
  | "book"
  | "brilliant"
  | "great"
  | "best"
  | "excellent"
  | "good"
  | "inaccuracy"
  | "miss"
  | "mistake"
  | "blunder";

export type Phase = "opening" | "middlegame" | "endgame";

export interface PvLine {
  uci_line: string[];
  san_line: string[];
  eval_cp: number | null;
  mate_in: number | null;
  win_pct_white: number;
  depth: number;
}

export interface PlyData {
  ply: number;
  move_number: number;
  side: "white" | "black" | null;
  uci: string | null;
  san: string | null;
  fen: string;
  eval_cp: number | null;
  mate_in: number | null;
  win_pct_white: number;
  best_move_uci: string | null;
  best_move_san: string | null;
  best_eval_cp: number | null;
  best_mate_in: number | null;
  pv_lines: PvLine[];
  pv_gap_win_pct: number;
  win_drop: number;
  cp_loss: number;
  accuracy: number | null;
  phase: Phase;
  classification: Classification | null;
  comment: string;
  is_key_moment: boolean;
  clock_seconds: number | null;
  time_spent_seconds: number | null;
  depth: number;
}

export interface PhaseSummary {
  accuracy: number | null;
  acpl: number | null;
  moves: number;
}

export interface SideSummary {
  accuracy: number | null;
  acpl: number | null;
  est_fide: number | null;
  moves: number;
  non_book_moves: number;
  avg_complexity: number;
  avg_think_seconds: number | null;
  counts: Record<Classification, number>;
  phases: Record<Phase, PhaseSummary>;
}

export interface GameSummary {
  white: SideSummary;
  black: SideSummary;
  key_moments: number[];
  duration_seconds: number;
  target_depth: number;
  preset: string;
  book_end_ply: number;
  middlegame_start_ply: number | null;
  endgame_start_ply: number | null;
}

export interface AnalysisProgress {
  game_id: string;
  status: "pending" | "analyzing" | "completed" | "failed" | "cancelled";
  current_ply?: number;
  total_plies?: number;
  depth?: number;
  nps?: number;
  eta_seconds?: number | null;
  error?: string;
}

export interface GameRecord {
  id: string;
  source: string;
  external_id: string | null;
  white: string;
  black: string;
  white_elo: number | null;
  black_elo: number | null;
  result: string;
  date: string;
  played_at?: string | null;
  event?: string | null;
  site?: string | null;
  round?: string | null;
  termination?: string | null;
  environment?: "online" | "otb";
  time_control: string;
  time_class: string;
  eco: string | null;
  opening_name: string | null;
  total_plies: number;
  book_end_ply: number;
  middlegame_start_ply: number | null;
  endgame_start_ply: number | null;
  endgame_type?: string | null;
  is_starred?: boolean;
  tags?: string[];
  notes?: string;
  status: "pending" | "analyzing" | "completed" | "failed";
  error_message: string | null;
  analysis_depth: number | null;
  engine_name: string | null;
  analyzed_at: string | null;
  created_at: string;
  white_accuracy: number | null;
  black_accuracy: number | null;
  white_acpl: number | null;
  black_acpl: number | null;
  white_est_fide: number | null;
  black_est_fide: number | null;
  white_blunders?: number | null;
  black_blunders?: number | null;
  white_mistakes?: number | null;
  black_mistakes?: number | null;
  white_brilliants?: number | null;
  black_brilliants?: number | null;
  summary?: GameSummary | null;
  progress: AnalysisProgress | null;
  pgn?: string;
  plies?: PlyData[];
}

export interface GamePatch {
  environment?: "online" | "otb";
  is_starred?: boolean;
  tags?: string[];
  notes?: string;
  event?: string;
  date?: string;
}

export interface Settings {
  threads: number;
  hash_mb: number;
  preset: "auto" | "quick" | "fast" | "balanced" | "deep";
  custom_depth: number;
  engine_path: string;
  board_theme: string;
  piece_set: string;
  board_light_color: string;
  board_dark_color: string;
  sound_enabled: boolean;
  my_usernames: string[];
  lichess_token?: string;
  syzygy_path?: string;
  use_lichess_tablebase?: boolean;
  use_lichess_explorer?: boolean;
}

export interface HealthInfo {
  status: string;
  hardware: {
    cpu_model: string;
    cpu_threads: number;
    recommended_threads: number;
    ram_gb: number;
    recommended_hash_mb: number;
    default_engine_path: string;
    default_engine_exists: boolean;
  };
  engine: {
    name: string;
    path: string;
    threads: number;
    hash_mb: number;
    status: string;
  };
  openings_loaded: number;
}

export interface RemoteGamePreview {
  source: string;
  external_id: string | null;
  pgn: string;
  white: string;
  black: string;
  white_elo: number | null;
  black_elo: number | null;
  result: string;
  date: string;
  played_at?: string | null;
  event?: string | null;
  site?: string | null;
  round?: string | null;
  termination?: string | null;
  environment?: "online" | "otb";
  time_control: string;
  time_class: string;
  eco: string | null;
  opening_name: string | null;
  total_plies: number;
  already_imported: boolean;
}

export interface BlunderDrill {
  game_id: string;
  ply: number;
  move_number: number;
  side: "white" | "black";
  fen_before: string;
  played_uci: string;
  played_san: string;
  best_uci: string;
  best_san: string;
  win_drop: number;
  classification: Classification;
  comment: string;
  opening_name: string;
  date: string;
  opponent: string;
  solved: boolean;
  attempts: number;
}

export interface InsightsResponse {
  active_player: string | null;
  using_all_sides: boolean;
  available_players: string[];
  games_analyzed: number;
  overview: {
    fide: {
      rating: number | null;
      margin: number | null;
      sample_size: number;
      confidence: string;
    };
    accuracy: number | null;
    acpl: number | null;
    non_book_moves: number;
    wdl: { win: number; draw: number; loss: number; unknown: number };
  } | null;
  phases: Record<
    Phase,
    {
      accuracy: number | null;
      acpl: number | null;
      est_fide: number | null;
      moves: number;
      blunders: number;
      blunder_rate: number;
    }
  >;
  trends: Array<{
    game_id: string;
    date: string;
    opponent: string;
    side: "white" | "black";
    result: string;
    accuracy: number | null;
    est_fide: number | null;
    opening_acc: number | null;
    middlegame_acc: number | null;
    endgame_acc: number | null;
  }>;
  classifications: Record<string, { count: number; per_100: number }>;
  weak_points: Array<{
    id: string;
    severity: "high" | "medium" | "low";
    title: string;
    metric: string;
    advice: string;
  }>;
  openings: Array<{
    eco: string;
    opening_name: string;
    color: "white" | "black";
    games: number;
    wins: number;
    draws: number;
    losses: number;
    win_rate: number;
    opening_accuracy: number | null;
    book_exit_eval: number | null;
    plus5_eval: number | null;
  }>;
  clock_buckets: Array<{
    label: string;
    moves: number;
    blunders: number;
    mistakes: number;
    blunder_rate: number;
    accuracy: number | null;
  }>;
  impulsive: {
    fast_moves: number;
    fast_blunder_rate: number;
    fast_accuracy: number | null;
    normal_moves: number;
    normal_blunder_rate: number;
    normal_accuracy: number | null;
  } | null;
  conversion: {
    up2_games: number;
    up2_win_rate: number | null;
    up4_games: number;
    up4_win_rate: number | null;
    down2_games: number;
    down2_save_rate: number | null;
  } | null;
  endgames?: Array<{
    endgame_type: string;
    label: string;
    games: number;
    moves: number;
    accuracy: number | null;
    blunders: number;
    blunder_rate: number;
    conversion_rate: number | null;
    conversion_games: number;
    save_rate: number | null;
    save_games: number;
  }>;
  blunder_drills: BlunderDrill[];
}

export interface LibraryStats {
  total: number;
  analyzed: number;
  pending: number;
  wins: number;
  draws: number;
  losses: number;
  win_rate: number;
  avg_accuracy: number | null;
  avg_fide: number | null;
  total_brilliants: number;
  total_blunders: number;
  player_scoped: boolean;
}

export interface PaginatedGamesResponse {
  items: GameRecord[];
  total: number;
  limit: number;
  offset: number;
  stats?: LibraryStats;
}

export interface LibraryQueryParams {
  search?: string;
  status?: string;
  time_class?: string;
  environment?: string;
  player?: string;
  color?: string;
  outcome?: string;
  date_from?: string;
  date_to?: string;
  eco?: string;
  endgame_type?: string;
  starred?: boolean;
  has_brilliant?: boolean;
  min_blunders?: number;
  min_acc?: number;
  max_acc?: number;
  sort_by?: string;
  sort_dir?: "asc" | "desc";
  limit?: number;
  offset?: number;
}

export interface ImportJob {
  job_id: string;
  source: "chesscom" | "lichess";
  username: string;
  since_date: string;
  status: "running" | "completed" | "cancelled" | "failed";
  fetched: number;
  imported: number;
  skipped_duplicates: number;
  filtered_out?: number;
  current_label: string;
  error: string | null;
  created_at: string;
}

export interface OpeningMoveStat {
  move_uci: string;
  move_san: string;
  next_position_key: string;
  games: number;
  share_pct: number;
  white_wins: number;
  draws: number;
  black_wins: number;
  score_pct: number;
  avg_opp_elo: number | null;
  avg_eval_cp: number | null;
  analyzed_count: number;
  mistake_count: number;
  is_user_turn: boolean;
  book_name: string | null;
}

export interface BookContinuation {
  move_uci: string;
  move_san: string;
  next_position_key: string;
  eco: string;
  name: string;
}

export interface OpeningMatchingGame {
  game_id: string;
  hit_ply: number;
  white: string;
  black: string;
  white_elo: number | null;
  black_elo: number | null;
  result: string;
  date: string;
  time_class: string;
  environment: "online" | "otb";
  white_accuracy: number | null;
  black_accuracy: number | null;
  status: string;
}

export interface OpeningPositionResponse {
  position_key: string;
  fen: string;
  turn: "white" | "black";
  eco: string | null;
  opening_name: string | null;
  using_all_sides: boolean;
  perspective: "white" | "black" | "both";
  pov_label: string;
  summary: {
    games: number;
    white_wins: number;
    draws: number;
    black_wins: number;
    perspective_wins: number;
    perspective_draws: number;
    perspective_losses: number;
    score_pct: number;
    avg_opp_elo: number | null;
    analyzed_games: number;
    avg_eval_cp: number | null;
  };
  moves: OpeningMoveStat[];
  book_continuations: BookContinuation[];
  games: OpeningMatchingGame[];
}

export interface SubtreeNode {
  move_san: string;
  move_uci: string;
  position_key: string;
  ply_offset: number;
  side: "white" | "black";
  games: number;
  share_pct: number;
  wins: number;
  draws: number;
  losses: number;
  score_pct: number;
  avg_eval_cp: number | null;
  is_problem_line: boolean;
  children: SubtreeNode[];
}

export interface SubtreeResponse {
  position_key: string;
  fen: string;
  turn: "white" | "black";
  max_depth: number;
  min_games: number;
  node_count: number;
  children: SubtreeNode[];
}

export interface MastersResponse {
  enabled: boolean;
  available: boolean;
  white: number;
  draws: number;
  black: number;
  opening?: { eco: string; name: string } | null;
  moves: Array<{
    uci: string;
    san: string;
    white: number;
    draws: number;
    black: number;
    averageRating?: number;
  }>;
}

export interface StudyLineStep {
  step: number;
  role: "user" | "opponent";
  uci: string;
  san: string;
  fen_before: string;
  fen_after: string;
}

export interface Sm2Fields {
  solved: boolean;
  attempts: number;
  ease_factor: number;
  interval_days: number;
  repetitions: number;
  lapses: number;
  next_review_at: string | null;
  is_due: boolean;
}

export interface OpeningStudyCard extends Sm2Fields {
  game_id: string;
  ply: number;
  position_key: string;
  move_number: number;
  side: "white" | "black";
  fen_before: string;
  best_uci: string;
  best_san: string;
  common_mistake_san: string;
  occurrences: number;
  games_reached: number;
  wins: number;
  draws: number;
  losses: number;
  avg_win_drop: number;
  impact_score: number;
  eco: string;
  opening_name: string;
  context: string;
  comment: string;
  training_line: StudyLineStep[];
  card_type: "opening";
}

export interface EndgameStudyCard extends Sm2Fields {
  game_id: string;
  ply: number;
  move_number: number;
  side: "white" | "black";
  fen_before: string;
  played_uci: string;
  played_san: string;
  best_uci: string;
  best_san: string;
  win_before: number;
  win_drop: number;
  classification: Classification;
  comment: string;
  endgame_type: string;
  endgame_label: string;
  objective: "convert" | "defend";
  opponent: string;
  date: string;
  card_type: "endgame";
}

export interface TacticStudyCard extends BlunderDrill, Sm2Fields {
  card_type: "tactic";
}

export interface StudiesResponse {
  summary: {
    total: number;
    due: number;
    solved: number;
    mastery_pct: number;
  };
  opening_studies: OpeningStudyCard[];
  endgame_studies: EndgameStudyCard[];
  tactic_drills: TacticStudyCard[];
}

export interface TablebaseResult {
  available: boolean;
  source: string | null;
  wdl: number | null;
  dtz: number | null;
  category: "win" | "draw" | "loss" | null;
  best_move_uci: string | null;
  best_move_san: string | null;
}

export interface EndgameStepResult {
  verdict: "ok" | "mistake";
  user_san: string;
  user_uci: string;
  best_uci: string | null;
  best_san: string | null;
  win_drop: number;
  reason: string;
  fen_after_user: string;
  reply_uci: string | null;
  reply_san: string | null;
  fen_after_reply: string | null;
  eval_cp: number | null;
  mate_in: number | null;
  win_pct_white: number;
  game_over: boolean;
  study_complete: boolean;
  tablebase: TablebaseResult;
}

export interface EvaluateMoveResult {
  uci: string;
  san: string;
  best_uci: string | null;
  best_san: string | null;
  eval_cp: number | null;
  mate_in: number | null;
  win_pct_white: number;
  win_drop: number;
  verdict: "best" | "excellent" | "good" | "worse";
}
