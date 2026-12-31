# Chess Game Review — Stabilization & Feature Roadmap Specification

## 1. Purpose & Product Vision

Upgrade the local Stockfish 19 Chess Game Review application from an early prototype into a reliable, fast, open-source-worthy personal chess training and analytics platform.

This specification covers:
- **Phase 0:** Fixing existing functional bugs, race conditions, and scaling bottlenecks.
- **Phase 1:** Non-destructive SQLite schema migrations, richer game metadata, and Online vs. OTB separation.
- **Phase 2:** Fast server-side Library search, multi-column sorting, filtering, and pagination.
- **Phase 3:** Bulk "Import All" with a hard date cutoff (Chess.com & Lichess), background import jobs, and immediate opening indexing.
- **Phase 4:** Interactive Personal Opening Tree Explorer (transposition-aware, win/draw/loss stats, subtree continuations, problem-line detection, and optional theory/Stockfish overlays).
- **Phase 5:** Custom Opening Studies (recurring mistakes + multi-move drills + spaced repetition) and Custom Endgame Studies (endgame type diagnostics + interactive play-out against Stockfish + optional Syzygy/tablebase support).

---

## 2. Architectural Invariants (Non-Negotiable)

1. **Local-first, zero-bloat stack:** Keep FastAPI + `python-chess` + SQLite (WAL) + React/TypeScript + Chessground. Do not introduce external database servers, ORMs, Redux/heavy state frameworks, or heavy UI component libraries.
2. **Flat dark charcoal UI:** Preserve the warm charcoal flat aesthetic in `frontend/src/styles.css` (`--bg: #1f1e1c`, `--panel: #272522`, `--surface: #312e2a`, `--accent: #81b64c`, tabular numerals `.num`). **Strictly zero CSS gradients.**
3. **Non-destructive migrations:** Existing `data/chess_review.db` files must migrate cleanly on startup without data loss. All schema upgrades must be idempotent and versioned via SQLite `PRAGMA user_version`.
4. **Responsive event loop:** Long-running or scan-heavy SQLite queries (bulk imports, insights aggregation, opening tree queries, backfill jobs) must run via `asyncio.to_thread(...)` so FastAPI WebSockets and live Stockfish exploration never stall.
5. **Dual-engine isolation:** Keep `_analyzer_engine` (batch analysis) and `_explorer_engine` (live MultiPV, Retry Move, Endgame Study play-out) isolated.
6. **Offline-safe test suite:** Every external HTTP dependency (Chess.com API, Lichess API, Lichess Explorer, Lichess Tablebase) must be cleanly mockable and covered by deterministic offline unit/integration tests alongside the existing real Stockfish test.

---

## 3. Phase 0 — Critical Bug Fixes & Tech Debt Hardening

Fix all known defects before adding new features.

### 3.1 Bug Fixes

1. **Stale closure in `frontend/src/components/EnginePanel.tsx`**
   - *Root cause:* `ws.onmessage` is registered inside `useEffect(..., [enabled])` and captures the initial `fen`, causing `if (msg.fen !== fen) return;` to discard every live update after the user navigates to another ply.
   - *Fix:* Store current `fen` in a `fenRef` updated on render/effect and compare `msg.fen !== fenRef.current`. Also send `{ action: "analyze", fen: fenRef.current, multipv: 3 }` inside `ws.onopen` using `fenRef.current`.

2. **Checkmate (`mate_in === 0`) display bugs (`frontend/src/utils/chess.ts`, `EvalBar.tsx`, `EvalGraph.tsx`)**
   - *Root cause:* `backend/app/engine.py` emits `mate_in = 0` with `eval_cp = +10000` (White delivered mate) or `-10000` (Black delivered mate). Currently:
     - `evalToBarPct()` returns `50` when `mateIn === 0`.
     - `EvalGraph.tsx:cpToGraphY()` maps `mateIn === 0` to `-10` (Black winning) even when White mated Black.
     - `EvalBar.tsx` sets `whiteWinning = false` when `mateIn === 0`.
   - *Fix:* When `mateIn === 0`, derive winner from `(evalCp ?? 0) >= 0` (so White checkmate -> `96%` bar height, `+10` graph point, White label position; Black checkmate -> `4%` bar height, `-10` graph point, Black label position). Add a shared helper `isWhiteWinning(evalCp, mateIn)` in `utils/chess.ts` used by both `EvalBar` and `EvalGraph`.

3. **Multi-game PGN deduplication bug (`backend/app/importers.py`, `backend/app/main.py`)**
   - *Root cause:* `parse_pgn_text()` sets `external_id = headers.get("Link") or headers.get("Site") or None`. Because `games` has a unique index on `(source, external_id)`, any multi-game PGN sharing `[Site "Vienna Open"]`, `[Site "Chess.com"]`, or `[Site "?"]` silently drops all games after the first.
   - *Fix:*
     - Only treat `Link` or `Site` as a URL external ID if it is a specific game URL (e.g., matches `https://lichess.org/<8-12 chars>` or `https://www.chess.com/game/...`).
     - Otherwise, compute a deterministic SHA-256 fingerprint (`pgn:<hex[:24]>`) from normalized `(white.lower(), black.lower(), date, result, " ".join(uci_moves))` so genuinely duplicate PGN imports are deduplicated while distinct games from the same tournament/site are always preserved.

4. **`BlunderDrillModal` snap-back & `ChessBoard` unnecessary resets (`BlunderDrillModal.tsx`, `ReviewView.tsx`, `ChessBoard.tsx`)**
   - *Root cause:* `BlunderDrillModal` always passes `fen={drill.fen_before}` and recreates `shapes = []` on every render. When `setStatus("checking")` or `setStatus("solved")` re-renders the component, `ChessBoard`'s `useEffect` calls `cg.set({ fen: drill.fen_before })`, snapping the user's played piece back to its origin square.
   - *Fix:*
     - Track `displayFen` and `lastMove` in `BlunderDrillModal` (updating immediately when the user plays a move, keeping it on the solved board when solved, and resetting back to `fen_before` only after a short delay or on "Try Again" when wrong).
     - Memoize `shapes`, `lastMove`, and `movableDests` in `BlunderDrillModal.tsx` and `ReviewView.tsx` so unrelated re-renders (e.g., WebSocket ticks or toasts) do not call `cg.set(...)` unnecessarily.

### 3.2 Tech Debt & Performance Hardening

5. **Eliminate double-loading of `OpeningBook` (`backend/app/openings.py`, `backend/app/main.py`)**
   - Do not auto-call `self.load()` inside `OpeningBook.__init__` when `main.py` already calls `opening_book.load()` inside `lifespan()` (add an optional `auto_load: bool = False` flag or guard cleanly so unit tests and startup each load at most once).
6. **Clean up duplicated `_interp()` branches in `backend/app/rating.py`**
   - Remove the redundant `if not descending / else` branch and unused `descending` flag (since both anchor tables are sorted by ascending `x`).
7. **Guard delete-during-analysis race & prune `_progress` (`backend/app/analyzer.py`, `backend/app/main.py`)**
   - In `AnalysisCoordinator._analyze_game()`, verify the game row still exists right before inserting plies and updating `games`; if deleted, abort quietly without broadcasting a `failed` event.
   - In `delete_game()`, remove `game_id` from `coordinator._progress`. Cap or prune completed/cancelled entries in `_progress` (e.g., keep active jobs + most recent 50 finished entries).
8. **Trim heavy payloads & SQLite projections**
   - In `backend/app/main.py`, stop parsing/sending `summary_json` in the `GET /api/games` list serializer (keep full `summary` on `GET /api/games/{game_id}`).
   - In `backend/app/insights.py`, replace `SELECT * FROM plies` with an explicit column list that excludes `pv_json`, and batch `IN (...)` queries in chunks of 500 IDs to stay well below SQLite variable limits.
   - Wrap `compute_insights()` calls in `asyncio.to_thread(...)` in `main.py`.
9. **Repo hygiene**
   - Add `frontend/tsconfig.tsbuildinfo` to `.gitignore` and remove it from git tracking (`git rm --cached frontend/tsconfig.tsbuildinfo` if tracked).

### 3.3 Phase 0 Acceptance Criteria
- New unit tests verify:
  - Importing a 3-game PGN sharing `[Site "Club Tournament"]` creates 3 distinct games, and re-importing the same PGN creates 0 duplicates.
  - Checkmate positions (`mate_in = 0, eval_cp = ±10000`) map properly in backend/frontend helpers.
  - Deleting a game while queued/analyzing does not raise foreign key errors or leak progress state.
  - `OpeningBook` loads once on startup.
- Existing `pytest`, `tsc --noEmit`, and `npm run build` all pass.

---

## 4. Phase 1 — Schema v2, Metadata Enrichment & Online/OTB Separation

### 4.1 Versioned SQLite Migration System (`backend/app/db.py`)

Implement an ordered migration runner in `init_db()` using `PRAGMA user_version`:
- **v0 -> v1:** Existing base schema (no-op if tables already exist).
- **v1 -> v2:** Idempotently add columns (checking `PRAGMA table_info(...)` before `ALTER TABLE` for safety) and create new tables/indexes:

**New columns on `games`:**
- `environment TEXT NOT NULL DEFAULT 'online'` — `'online'` or `'otb'`
- `played_at TEXT` — Normalized UTC ISO timestamp (`YYYY-MM-DDTHH:MM:SSZ`) for exact chronological sorting even among games played on the same day
- `event TEXT`
- `site TEXT`
- `round TEXT`
- `termination TEXT`
- `white_blunders INTEGER`
- `black_blunders INTEGER`
- `white_mistakes INTEGER`
- `black_mistakes INTEGER`
- `white_brilliants INTEGER`
- `black_brilliants INTEGER`
- `endgame_type TEXT` — Canonical endgame classification from `endgame_start_ply` (populated in Phase 5, column created now)
- `is_starred INTEGER NOT NULL DEFAULT 0`
- `tags_json TEXT NOT NULL DEFAULT '[]'`
- `notes TEXT NOT NULL DEFAULT ''`

**Indexes on `games`:**
- `idx_games_played_at ON games (played_at DESC, created_at DESC)`
- `idx_games_env_status ON games (environment, status)`
- `idx_games_time_class ON games (time_class)`
- `idx_games_eco ON games (eco)`
- `idx_games_starred ON games (is_starred)`

**New table `opening_transitions` (created in v2, used in Phases 3–5):**

```sql
CREATE TABLE IF NOT EXISTS opening_transitions (
    game_id TEXT NOT NULL REFERENCES games(id) ON DELETE CASCADE,
    ply INTEGER NOT NULL,
    position_key TEXT NOT NULL,      -- board.epd() BEFORE the move
    next_position_key TEXT NOT NULL, -- board.epd() AFTER the move
    move_uci TEXT NOT NULL,
    move_san TEXT NOT NULL,
    side TEXT NOT NULL,              -- 'white' | 'black'
    PRIMARY KEY (game_id, ply)
);
CREATE INDEX IF NOT EXISTS idx_ot_pos ON opening_transitions (position_key);
CREATE INDEX IF NOT EXISTS idx_ot_next_pos ON opening_transitions (next_position_key);
CREATE INDEX IF NOT EXISTS idx_ot_game ON opening_transitions (game_id);
```

**Extend `puzzle_progress` (in v2, used in Phase 5):**
Add spaced-repetition & card-type columns:
- `card_type TEXT NOT NULL DEFAULT 'tactic'` (`'tactic' | 'opening' | 'endgame'`)
- `position_key TEXT`
- `ease_factor REAL NOT NULL DEFAULT 2.5`
- `interval_days REAL NOT NULL DEFAULT 0.0`
- `repetitions INTEGER NOT NULL DEFAULT 0`
- `lapses INTEGER NOT NULL DEFAULT 0`
- `next_review_at TEXT`

**Settings additions (`config.py` / `db.py`):**
- `lichess_token: str = ""` (optional personal token for faster Lichess bulk imports)
- `syzygy_path: str = ""` (optional local Syzygy tablebase directory)
- `use_lichess_tablebase: bool = False` (opt-in online 7-piece tablebase lookups)
- `use_lichess_explorer: bool = False` (opt-in Lichess Masters overlay in Opening Explorer)

### 4.2 Metadata Extraction, Time Controls & Backfill

1. **Rich PGN metadata (`backend/app/importers.py`):**
   - Extract `Event`, `Site`, `Round`, `Termination`, `UTCDate`, `UTCTime`, `Date`, `StartTime`.
   - Build `played_at`:
     - Prefer Chess.com `end_time` or Lichess `createdAt` when fetching from APIs.
     - For PGNs, combine `UTCDate` + `UTCTime` (or `Date` + `StartTime`, falling back to `Date` + `00:00:00`), normalizing `YYYY.MM.DD` -> `YYYY-MM-DD`, safely ignoring malformed `????.??.??` dates (falling back to `created_at`).
   - Improve `parse_time_control(tc)`:
     - Recognize Chess.com daily / correspondence controls like `"1/259200"` -> `("correspondence", 0)`.
     - Recognize multi-stage OTB controls like `"40/5400+30:1800+30"` -> `("classical", 30)` (preserving increment!).
   - **Auto-detect `environment`:**
     - `source in ("chesscom", "lichess")` -> `'online'`.
     - For PGN imports: inspect `Site`/`Event`/`Link`; if it references `chess.com`, `lichess.org`, `chess24`, `icc`, `fics`, or `playchess`, default to `'online'`, else `'otb'`. Always allow explicit user override on import.
   - **Immediate ECO lookup on import:** Match `OpeningBook.match_game_opening()` during import (not only after Stockfish analysis) so newly imported unanalyzed games immediately display ECO codes and opening names in the Library.

2. **Populate blunder/mistake/brilliant counts in `analyzer.py`:**
   - When `_analyze_game()` writes `games`, also populate `white_blunders`, `black_blunders`, `white_mistakes`, `black_mistakes`, `white_brilliants`, `black_brilliants`.

3. **One-time idempotent backfill on startup:**
   - For any existing rows with `played_at IS NULL` or missing `white_blunders` (when `summary_json IS NOT NULL`), backfill from `pgn` / `summary_json`.
   - For any existing games missing `opening_transitions` rows, backfill opening transitions (up to ply 30) in a background task on startup without blocking server boot.

### 4.3 Editable Game Metadata Endpoint & UI

- Add `PATCH /api/games/{game_id}` accepting optional `{ environment, is_starred, tags, notes, event, date }`.
- In `ImportModal.tsx` (PGN tab): add an `Environment` selector (`Auto-detect` / `Online` / `OTB`).
- In `ReviewView.tsx` and `LibraryView.tsx`: show a clean flat `OTB` / `Online` pill (clickable to toggle or edit), star/favorite toggle, and a compact notes/tags popover in Review.
- Thread `environment` (`all | online | otb`) into `GET /api/insights` and `InsightsView.tsx`.

### 4.4 Phase 1 Acceptance Criteria
- Opening an existing v1 database upgrades smoothly to v2 with zero errors and backfills `played_at`, counts, and `opening_transitions`.
- OTB classical time controls (`40/5400+30:1800+30`) and correspondence controls (`1/259200`) parse accurately.
- `PATCH /api/games/{id}` persists `environment`, `is_starred`, `tags`, and `notes`.
- Insights correctly isolates Online vs. OTB stats when filtered.

---

## 5. Phase 2 — Server-Side Library Sorting, Filtering & Pagination

Make finding any game effortless even with 5,000+ games in SQLite.

### 5.1 Backend API (`GET /api/games`)

Upgrade `GET /api/games` to execute sorting, filtering, and pagination in SQLite (offloaded via `asyncio.to_thread`):

- **Query parameters:**
  - `search`: case-insensitive match against `white`, `black`, `opening_name`, `eco`, `event`, `tags_json`, `notes`
  - `status`: `all | completed | analyzing | pending | failed`
  - `time_class`: `all | bullet | blitz | rapid | classical | correspondence | unknown`
  - `environment`: `all | online | otb`
  - `player`: optional player name (defaults to `settings.my_usernames` when player-relative filters like `color` or `outcome` are used)
  - `color`: `all | white | black` (relative to `player` / `my_usernames`)
  - `outcome`: `all | win | draw | loss` (relative to `player` / `my_usernames`)
  - `date_from`, `date_to`: `YYYY-MM-DD`
  - `eco`: ECO prefix filter (e.g., `B90` or `C`)
  - `endgame_type`: filter by endgame category
  - `starred`: `true | false`
  - `has_brilliant`: `true | false`
  - `min_blunders`: integer
  - `min_acc`, `max_acc`: float range (against player's side if `player`/`my_usernames` set, else max side)
  - `sort_by`: `played_at | created_at | my_accuracy | max_accuracy | my_fide | max_fide | opponent_elo | total_plies | my_blunders | eco`
  - `sort_dir`: `asc | desc`
  - `limit`: default `100`, max `500`
  - `offset`: default `0`

- **Response shape:**

```json
{
  "items": [],
  "total": 1420,
  "limit": 100,
  "offset": 0
}
```

  *(Each entry in `items` is a lightweight GameSummaryRow object with NO `pgn` and NO `summary_json`. Ensure `App.tsx`, `api.ts`, `LibraryView.tsx`, and any tests update cleanly to the paginated response.)*

- **Add `POST /api/games/analyze-filtered` (or batch selection support):** allow queueing all unanalyzed games matching the current filter (with a safety cap & confirmation in UI, e.g., "Queue next 25 unanalyzed").

### 5.2 Frontend (`LibraryView.tsx`)

- **Debounced server-backed queries** (250ms debounce on search input) so the UI stays snappy at thousands of games.
- **Clickable column headers** with clear sort direction arrows (`↑` / `↓`): Date/Played, Players, Opening (ECO), Result (colored W/D/L pill when user matched), Speed/Env, Accuracy, Est. FIDE, Moves/Blunders, Status.
- **Quick filter chips + collapsible "More Filters" row:**
  - Always visible: Search box, Environment (`All / Online / OTB`), Speed, Status, Outcome (`All / Wins / Draws / Losses`), Color (`All / White / Black`), and a `Filters` toggle button.
  - Collapsible row: Date range (`From` / `To`), Accuracy range, ECO prefix, `Starred only`, `Has Brilliant !!`, `Has Blunders ??`.
- **Inline actions:** Star toggle, quick OTB/Online badge, open in Review, Analyze, Delete, plus clean Pagination controls (`Showing 1–100 of 1,420`, Prev/Next).

### 5.3 Phase 2 Acceptance Criteria
- Sorting by `played_at`, `my_accuracy`, `my_fide`, `opponent_elo`, `total_plies`, `my_blunders`, and `eco` works in both `asc` and `desc` directions with SQLite-backed unit tests.
- Filtering by `environment`, `outcome`, `color`, `date_from`/`date_to`, `starred`, and `has_brilliant` returns exact expected subsets and accurate `total` count.
- `GET /api/games` payload does not include `pgn` or `summary_json`.

---

## 6. Phase 3 — Bulk "Import All" with Hard Date Cutoff

Allow importing all games from the past X months (or since an exact date) from Chess.com or Lichess without freezing the browser or triggering runaway Stockfish queues.

### 6.1 Backend Importers (`backend/app/importers.py`)

1. **Chess.com date-cutoff generator (`iter_chesscom_games_since`)**
   - Fetch `/pub/player/{username}/games/archives`.
   - Parse `YYYY/MM` from each archive URL and filter to archives `>= cutoff_year_month` (include the cutoff month itself to handle timezone boundaries).
   - Iterate newest-to-oldest sequentially with gentle rate-limit pacing (`~0.15s` between archive requests) and exponential backoff on HTTP `429` or `5xx` (up to 4 retries).
   - For each game in an archive:
     - Skip non-standard variants (`rules != "chess"` or missing `pgn`).
     - Stop / skip games whose `end_time` (Unix seconds) `< cutoff_epoch`.
     - Yield normalized game dict with exact `played_at`, `environment="online"`, `source="chesscom"`, `external_id=g["url"]`.

2. **Lichess streaming date-cutoff generator (`iter_lichess_games_since`)**
   - Call `https://lichess.org/api/games/user/{username}` with `since=<cutoff_epoch_ms>`, `clocks=true`, `opening=true`, `pgnInJson=true`, `perfType=ultraBullet,bullet,blitz,rapid,classical,correspondence` (no `max` cap, or optional user-defined safety cap).
   - If `settings.lichess_token` is configured, include `Authorization: Bearer <token>`.
   - Stream NDJSON line-by-line using `async with client.stream("GET", ...)` (`aiter_lines()`) instead of buffering `resp.text`.
   - Handle HTTP `429` cleanly with backoff and clear error messages for `404` / `401`.

### 6.2 Background Import Coordinator (`backend/app/import_jobs.py`)

Create `ImportCoordinator` mirroring `AnalysisCoordinator`:
- Tracks active and recent import jobs (`job_id`, `source`, `username`, `since_date`, `status`: `running | completed | cancelled | failed`, `fetched`, `imported`, `skipped_duplicates`, `current_label`, `error`).
- Commits imported games in SQLite batches (e.g., every 25 games via `asyncio.to_thread`) and immediately writes `opening_transitions` + ECO metadata for each new game.
- **Defaults `auto_analyze = False` for bulk imports.** Supports optional `auto_analyze_limit: int = 0` (e.g., analyze only the newest 10–25 games automatically if requested).
- Supports clean cancellation mid-import (`POST /api/import/jobs/{job_id}/cancel`).
- Broadcasts live job progress over WebSocket (add `import_jobs` snapshot + `type: "import_progress"` events on `/ws/analysis`, or a dedicated `/ws/imports` endpoint).

**Endpoints (`backend/app/main.py`):**
- `POST /api/import/bulk` — `{ source: "chesscom" | "lichess", username: string, since_date: "YYYY-MM-DD", auto_analyze_limit?: number, preset?: string }` -> returns `{ job_id }`.
- `GET /api/import/jobs` & `GET /api/import/jobs/{job_id}`.
- `POST /api/import/jobs/{job_id}/cancel`.

### 6.3 Frontend (`ImportModal.tsx`, `SettingsModal.tsx`, `App.tsx`)

- Inside both Chess.com and Lichess tabs of `ImportModal.tsx`, provide a segmented switch:
  - **Pick Recent** (existing preview-and-select workflow).
  - **Import All Since Date** (quick presets: `1 month`, `3 months`, `6 months`, `12 months`, `All time`, plus exact `<input type="date">` cutoff).
- Show an explicit, clear note in bulk mode: *"Bulk-imported games are indexed immediately for Library & Opening Explorer. Queue engine analysis afterward for the games you want reviewed."* (with an optional dropdown: `Do not auto-analyze (recommended)` / `Auto-analyze newest 10` / `Auto-analyze newest 25`).
- Display live bulk import progress banner (fetched / newly imported / duplicates skipped / Cancel button) that persists cleanly even if the user closes the modal while the import runs in the background.
- In `SettingsModal.tsx`, add an optional password-masked input for **Lichess Personal API Token** (for faster bulk downloads).

### 6.4 Phase 3 Acceptance Criteria
- Mocked HTTP tests verify:
  - Chess.com bulk import filters archive months strictly by cutoff, stops at `end_time < cutoff`, retries on `429`, and skips duplicates idempotently on re-run.
  - Lichess bulk import passes `since` in Unix ms, streams NDJSON incrementally, attaches Bearer token when configured, and handles cancellation.
  - Every imported game populates both `games` (with ECO + `played_at`) and `opening_transitions` without needing engine analysis.

---

## 7. Phase 4 — Interactive Opening Tree Explorer

Give the user a fast, transposition-aware personal repertoire explorer covering both analyzed and unanalyzed games.

### 7.1 Opening Transition Indexing (`backend/app/opening_tree.py`, `backend/app/openings.py`)

- `OPENING_TREE_MAX_PLY = 30` (15 full moves).
- Helper `extract_opening_transitions(game_id, pgn_text, max_ply=30)` replays up to `max_ply` moves and returns rows `(game_id, ply, position_key, next_position_key, move_uci, move_san, side)` where `position_key = board.epd()` (normalized 4-field FEN with legal en-passant only, enabling exact transposition merging).
- Extend `OpeningBook` in `backend/app/openings.py` with an in-memory child-move lookup (`lookup_book_continuations(position_key)`) built during `load()` so the explorer can show recognized ECO theory continuations offline at zero cost.

### 7.2 Backend Opening Tree Query Engine (`backend/app/opening_tree.py`)

All queries accept a shared filter object:
- `player` (defaults to `settings.my_usernames`; if empty, treats stats from White POV or both sides with an informational banner)
- `perspective`: `'white' | 'black' | 'both'`
- `environment`: `'all' | 'online' | 'otb'`
- `time_class`: `'all' | ...`
- `date_from`, `date_to`
- `min_opp_elo`, `max_opp_elo`

**Endpoints:**
1. **`GET /api/openings/position`** (`position_key` or `fen`, plus filters):
   - Normalizes input FEN -> `board.epd()`.
   - Queries `opening_transitions JOIN games` (and `LEFT JOIN plies` on `(game_id, ply)` for analyzed evals/classifications).
   - Returns:
     - `position_key`, `fen`, `turn` (`'white' | 'black'`), `eco`, `opening_name`
     - `summary`: `{ games, white_wins, draws, black_wins, perspective_wins, perspective_draws, perspective_losses, score_pct, avg_opp_elo, analyzed_games, avg_eval_cp }`
     - `moves`: list of moves played from this position, each containing:
       - `move_uci`, `move_san`, `next_position_key`
       - `games`, `share_pct` (percentage of games from this position choosing this move)
       - `white_wins`, `draws`, `black_wins`, `score_pct` (from perspective POV)
       - `avg_opp_elo`, `avg_eval_cp`, `analyzed_count`, `mistake_count` (inaccuracy/miss/mistake/blunder count on this move)
       - `is_user_turn`: boolean (clearly distinguishing *my moves* vs *opponent responses*)
       - `book_name`: ECO opening name if this move reaches a known theory line
     - `book_continuations`: known ECO book moves from `OpeningBook` not yet played by the user (optional reference).
     - `games`: top 15 matching games (sorted newest first) with `game_id`, `white`, `black`, `result`, `date`, `time_class`, `environment`, `white_accuracy`, `black_accuracy` so the user can jump directly to `Review`.

2. **`GET /api/openings/subtree`** (`position_key` or `fen`, `max_depth=4` [clamped 1..8], `min_games=2`, `max_nodes=400`, plus filters):
   - Performs a bounded BFS/DFS over the user's **played** transitions starting from `position_key` up to `max_depth` plies deep (stopping branches below `min_games` or when node budget is reached).
   - Returns a compact tree structure where each node includes `{ move_san, move_uci, position_key, ply_offset, side, games, share_pct, wins, draws, losses, score_pct, avg_eval_cp, is_problem_line, children }`.
   - Flags `is_problem_line = True` when `games >= 3` and (`score_pct < 42.0` OR `avg_eval_cp` from user POV `<= -80`).
   - *(Note: Exhaustively enumerating all ~35^N legal chess moves is mathematically infeasible; the subtree covers every played continuation up to `max_depth`, paired with live Stockfish MultiPV + ECO book + optional Lichess Masters API for unplayed theoretical continuations.)*

3. **`GET /api/openings/masters`** (opt-in proxy, only active when `settings.use_lichess_explorer` is enabled):
   - Proxies `https://explorer.lichess.ovh/masters?fen=...` with an in-memory LRU cache (e.g., 500 positions) and graceful offline fallback.

### 7.3 Frontend (`OpeningExplorerView.tsx`)

Add a top-level **`Openings`** tab in `App.tsx`:
- **Top Filter Bar:** Player selector, Color (`As White` / `As Black`), Environment (`All / Online / OTB`), Speed, Date range.
- **Left Column (Interactive Board):**
  - Reusable `ChessBoard` in free-play legal-move mode (drag any legal move on the board to explore; automatically flips to Black when `As Black` is selected).
  - Move-sequence breadcrumb bar (click any move in the sequence to jump back), Back / Forward / Reset / Flip buttons, Copy FEN.
  - Visual board arrows for top 3 most-played moves from the current position (green for user's moves, blue for opponent responses).
- **Right Column (3 Tabs):**
  1. **Explorer (Moves):**
     - Current position header: ECO code + Opening Name, total games, W/D/L bar, perspective win %, average eval.
     - Table of moves played from this position (clearly labeled *"Your Moves"* or *"Opponent Responses"* depending on whose turn it is), with columns: Move, Games & Share %, W/D/L bar + Score %, Avg Eval. Clicking any row plays that move on the board.
     - Collapsible sections below for: **ECO Theory Moves** (local, always available), **Live Stockfish MultiPV** (reusing `EnginePanel` on current FEN), and optional **Masters DB** (if enabled in Settings).
  2. **Tree (Depth N):**
     - Depth selector (`2` / `4` / `6` / `8` plies) and Min Games filter (`1` / `2` / `3` / `5`).
     - Expandable/collapsible indented tree of all played continuations from the current position up to depth N, showing games, share %, W/D/L score %, avg eval, and a subtle warning marker on **Problem Lines**. Clicking any node jumps the board directly to that position.
  3. **Games:**
     - List of matching games reaching the current position, with one-click jump into `ReviewView` (ideally opening directly at the ply where that position occurred).

### 7.4 Phase 4 Acceptance Criteria
- Transposition test: two games reaching the same position via different move orders (`1. d4 Nf6 2. c4 e6` vs `1. c4 e6 2. d4 Nf6`) aggregate into a single node with combined counts and accurate win/draw/loss %.
- Unanalyzed games appear immediately in the Opening Tree with accurate W/D/L stats, and analyzed games enrich nodes with average eval and mistake counts.
- Subtree endpoint enforces `max_depth`, `min_games`, and `max_nodes` safely without infinite loops on threefold-repetition cycles (prevent cycles within a single path).
- Querying a 1,000-game dataset responds well under 100ms in tests.

---

## 8. Phase 5 — Custom Opening Studies, Endgame Studies & Spaced Repetition

Upgrade one-off Blunder Drills into a genuinely effective personal training studio.

### 8.1 Endgame Type Classifier (`backend/app/endgames.py`)

Create a deterministic classifier `classify_endgame(board: chess.Board) -> str` based on non-king piece counts:
- `pawn`: only kings and pawns
- `rook`: rooks (+ pawns), no queens or minors
- `queen`: queens (+ pawns), no rooks or minors
- `opposite_bishops`: single bishop each on opposite square colors (+ pawns)
- `same_bishops`: bishops only on same color (+ pawns)
- `knight`: knights (+ pawns), no other pieces
- `bishop_vs_knight`: bishop(s) vs knight(s) (+ pawns)
- `minor`: other minor-piece-only endgames
- `rook_minor`: rook + minor piece(s) (+ pawns)
- `heavy`: queen + rook(s) (+ pawns)
- `other`: mixed fallback

Integrate into:
- `analyzer.py`: compute and store `games.endgame_type` from `boards[endgame_start_ply]` whenever `endgame_start_ply` is not None (plus backfill existing analyzed games).
- `insights.py` + `InsightsView.tsx`: add an **Endgame Breakdown** table (per endgame type: games, accuracy, blunder rate, conversion rate from >= +1.5, defense/save rate from <= -1.5) and emit a Weak-Point Diagnostic when a specific endgame type lags significantly (e.g., >= 3 games and conversion < 55% or blunder rate >= 12%).

### 8.2 Optional Syzygy / Tablebase Service (`backend/app/tablebase.py`)

- When a position has `<= 5` (or `<= 7`) pieces total:
  - If `settings.syzygy_path` is set and valid, probe local tablebases via `chess.syzygy.open_tablebase(path)` (WDL + DTZ).
  - Else if `settings.use_lichess_tablebase` is `True`, query `https://tablebase.lichess.ovh/standard?fen=...` with an in-memory LRU cache and graceful offline fallback.
- Return normalized `{ available, source, wdl, dtz, category, best_move_uci, best_move_san }` (`category`: `'win' | 'draw' | 'loss'`).
- Never block or fail studies if tablebases are unavailable — fall back seamlessly to Stockfish.

### 8.3 Spaced Repetition & Study Generator (`backend/app/studies.py`)

Use SM-2 scheduling persisted in `puzzle_progress` (`ease_factor`, `interval_days`, `repetitions`, `lapses`, `next_review_at`):
- Clean solve (0 wrong attempts, no hint): `repetitions += 1`, `interval = 1d -> 3d -> prev * ease_factor`, `ease_factor = min(3.0, ease + 0.1)`.
- Solved with 1 retry: `interval = max(1.0, prev * 0.8)`, `ease_factor = max(1.3, ease - 0.1)`.
- Failed / revealed solution: `repetitions = 0`, `lapses += 1`, `interval = 0.5` (review again in 12 hours), `ease_factor = max(1.3, ease - 0.2)`.

Provide three focused study decks via `GET /api/studies` (filterable by `player`, `color`, `environment`, `time_class`, `due_only`):

1. **Opening Studies (`card_type = 'opening'`):**
   - Cluster user opening mistakes (`phase == 'opening'` or `ply <= book_end_ply + 10`, `classification in ('inaccuracy', 'miss', 'mistake', 'blunder')`, `win_drop >= 6.0`) by `position_key` (`board.epd()`).
   - Rank by **Impact Score** = `occurrences * avg_win_drop` (plus frequency bonus if the position is reached repeatedly in `opening_transitions`).
   - For each study card, assemble a **multi-move training line (3–5 plies)**:
     - Start at `fen_before` (the exact recurring position).
     - After the user finds an acceptable move (`best` or `win_drop <= 2.5%`), the opponent automatically replies with either (a) the most common opponent response in that resulting position from `opening_transitions` (if played >= 2 times), or (b) Stockfish's best reply from the PV.
     - Repeat for 2–3 user moves so the user drills the actual opening idea/tactic, not just a single isolated move.
   - Surface context on the card: *"Reached in 5 games (won 1, lost 4). You played Be3 3 times (-14.2% avg win drop)."*

2. **Endgame Studies (`card_type = 'endgame'`):**
   - Select critical endgame mistakes (`phase == 'endgame'`, `classification in ('miss', 'mistake', 'blunder')`, `win_drop >= 10.0`), tagged with `endgame_type` and **objective**:
     - `'convert'` (user had >= +1.5 pawns / >= 68% win% and threw away the win)
     - `'defend'` (position was roughly equal / holdable >= 35% win% and user blundered into a loss)
   - Group & filter by `endgame_type` (`Rook + Pawn`, `Pawn-only`, `Opposite-Colored Bishops`, etc.).
   - **Interactive Play-Out Endpoint (`POST /api/studies/endgame/step`):**
     - Input: `{ fen, user_uci, objective: 'convert' | 'defend', difficulty?: 'club' | 'strong' | 'max' }`.
     - Validates move legality, evaluates user move with `_explorer_engine` (and optional Tablebase WDL check).
     - Evaluates whether the user preserved the objective:
       - If tablebase available: check if theoretical WDL degraded (`win -> draw/loss` or `draw -> loss`).
       - Else: check Stockfish `win_drop <= 4.5%` (for `'convert'`, also stays >= 62% win%; for `'defend'`, stays >= 35% win%).
     - If the move is acceptable and game is not over, `_explorer_engine` immediately computes and returns a strong opponent reply (`reply_uci`, `reply_san`, `fen_after_reply`, `eval_cp`, `mate_in`, `win_pct_white`, `tablebase_status`).
     - If the move blows the objective, return `verdict: "mistake"` with `best_san`, `win_drop`, and explanation so the user can retry that step or request a hint.
     - Study succeeds after the user survives/converts for target plies (e.g., 6–10 user moves cleanly, or checkmate/decisive promotion/theoretical tablebase win or draw achieved).

3. **Tactical Blunder Drills (`card_type = 'tactic'`):**
   - Preserves and integrates the existing middlegame blunder drills into the same SM-2 spaced-repetition queue so all three training modes share a unified progress system.

### 8.4 Frontend (`StudiesView.tsx`)

Add a clean top-level **`Studies`** tab (final topbar nav: `Review | Library | Openings | Insights | Studies`):
- **Header strip:** Due for Review count, Solved count, Study Streak / Mastery summary, plus Player & Online/OTB filters.
- **Three sub-tabs:**
  1. **Opening Studies:** Ranked recurring opening mistake cards (frequency, ECO/opening, common mistake played, avg win drop, due status) + interactive multi-move line drill board with hint/retry/explanation and SM-2 feedback.
  2. **Endgame Studies:** Endgame category filter chips (`All`, `Rook + Pawn`, `Pawn-only`, `Minor`, `Queen`, etc.) + interactive **Play-Out vs. Stockfish** board with live objective badge (*"Goal: Convert Winning Endgame"* or *"Goal: Hold the Draw"*), live move-by-move status, optional Tablebase WDL badge, Hint / Undo Step / Restart Position / Finish & Record controls.
  3. **Tactical Blunders:** Existing blunder drills upgraded with SM-2 due filtering and fixed board rendering.
- Keep the existing "Practice Blunder Drills" button in `InsightsView.tsx` routing smoothly into `Studies`.

### 8.5 Phase 5 Acceptance Criteria
- Unit tests verify:
  - `classify_endgame()` accurately classifies all 11 endgame categories.
  - Opening study clustering merges identical `epd()` positions across games and ranks by `occurrences * avg_win_drop`.
  - SM-2 scheduling updates `ease_factor`, `interval_days`, `repetitions`, `lapses`, and `next_review_at` correctly for pass, pass-with-retry, and fail.
  - `POST /api/studies/endgame/step` works end-to-end with real Stockfish 19 (accepting a winning move + returning a legal Stockfish reply, and rejecting a blunder with a better move suggestion).
  - Tablebase service falls back cleanly when unconfigured or offline.

---

## 9. Final Verification Checklist

Before declaring completion:
1. Run `cd backend && uv run pytest -v` — all existing and newly added tests pass with 0 failures.
2. Run `cd frontend && npx tsc --noEmit && npm run build` — 0 TypeScript errors, clean Vite production build.
3. Verify zero CSS gradients were introduced in `frontend/src/styles.css`.
4. Verify an existing SQLite DB migrates cleanly without losing games, plies, or settings.
5. Update `README.md` to document Online/OTB separation, Bulk Import with date cutoff, Opening Tree Explorer, Opening & Endgame Studies, and optional Lichess token / Syzygy settings.