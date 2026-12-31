# Chess Game Review (Local Stockfish 19)

A fast, flat, zero-bloat local chess game review, repertoire explorer, and training studio running **Stockfish 19** natively on your CPU — with Chess.com-style Game Review feedback, Online vs. OTB separation, server-side Library filtering, bulk imports with hard date cutoffs, transposition-aware Opening Tree exploration, and SM-2 spaced-repetition Opening & Endgame Studies.

## Quick Start

```bash
./run.sh
```

Then open **http://127.0.0.1:8765** in your browser.

On first launch:
1. Click **Load Sample Games** to test Stockfish 19 immediately (includes Kasparov's Immortal and a rapid game with clocks), **or**
2. Click **Import** to pull recent or bulk games from **Chess.com**, **Lichess**, or a **.pgn** file.
3. Open **Settings** to configure CPU threads, Hash memory, board theme, sound effects, your usernames, and optional online/tablebase integrations.

## Features

- **Native Stockfish 19 Dual-Engine Architecture**: dedicated multi-threaded batch analyzer (`_analyzer_engine`) isolated from the responsive live MultiPV explorer / retry / endgame play-out engine (`_explorer_engine`).
- **Game Review & Tactile Feedback**:
  - Animated vertical Eval Bar, on-square classification badges (`!!`, `!`, `★`, `?!`, `×`, `?`, `??`, `B`), Web Audio sound synthesizer, interactive Eval Graph with phase dividers and hover/drag ply scrubbing, **Show Line** refutation playback, **Retry Move** mode, and a pawn **Underpromotion Picker** (`Q`/`R`/`B`/`N`).
  - **Annotated PGN Export & Copy FEN**: export any analyzed game with preserved headers, accuracy/FIDE summary, `[%eval]` and `[%clk]` tags, NAG symbols, human comments, and refutation sidelines directly from Review.
  - **Summary Report Card**: animated accuracy %, estimated game FIDE rating, Opening / Middlegame / Endgame accuracy split, clickable move tallies, and re-run at deeper presets.
- **Online vs. OTB Separation & Metadata**:
  - Auto-detects `Online` vs. `OTB` on import (with explicit override on PGN import), parses multi-stage OTB classical time controls (`40/5400+30:1800+30`) and correspondence (`1/259200`), and supports starring, tagging, and personal notes directly from Library or Review.
- **Server-Side Library (`Library` tab)**:
  - Fast SQLite-backed search, multi-column sorting (`Played`, `Opening`, `Accuracy`, `Est. FIDE`, `Opponent Elo`, `Moves / ??`), quick filters (`Online/OTB`, speed, status, W/D/L, color), collapsible advanced filters (date range, ECO prefix, accuracy range, starred, has brilliant, has blunders), pagination, **Queue Next 25** batch analysis, **Delete Selected** batch delete, and per-row **Cancel Analysis**.
- **Bulk "Import All" with Hard Date Cutoff**:
  - In **Import → Chess.com / Lichess → Import All Since Date**, import games down to any cutoff date (1/3/6/12 months, All time, or exact date) in the background with rate-limit pacing, HTTP 429 retry, deduplication, and persistent live progress + Cancel button.
  - Bulk-imported games are indexed immediately with ECO openings and `opening_transitions` without triggering runaway Stockfish queues (default `Do not auto-analyze`; optional newest 10/25).
- **Interactive Opening Tree Explorer (`Openings` tab)**:
  - Transposition-aware (`board.epd()`) repertoire explorer covering both analyzed and unanalyzed games.
  - Free-play legal-move board with top-3 move arrows (green = your moves, blue = opponent responses), `As White` / `As Black` / `Both` perspective switcher, **Set FEN** position loader, breadcrumb navigation (preserved when jumping into **Tree** nodes), **Explorer** moves table + local ECO Theory + live Stockfish MultiPV + optional Lichess Masters DB, bounded cycle-free **Tree** view with **Problem Line** detection, and **Games** list jumping directly into Review at the matching ply.
- **Insights & Diagnostics (`Insights` tab)**:
  - Calibrated multi-game FIDE estimate (`± margin`), phase strength, Online vs. OTB filtering, FIDE / Accuracy trend chart, opening repertoire breakdown, time-trouble / impulsive-move analysis (from PGN `%clk` tags), advantage conversion & defense rates, and **Endgame Breakdown** by canonical endgame type (11 categories).
- **Custom Studies Studio (`Studies` tab — SM-2 Spaced Repetition)**:
  - **Opening Studies**: clusters recurring opening mistakes by `epd()` ranked by impact (`occurrences × avg_win_drop`) with multi-move training lines built from your most common opponent replies and Stockfish PVs.
  - **Endgame Studies**: interactive **Play-Out vs. Stockfish** with explicit objective (`Convert` or `Defend`), difficulty selector (`Club` / `Strong` / `Max`), optional Syzygy / Lichess 7-piece tablebase WDL checks, dynamic current-position **Hint** (tablebase or Stockfish), target-move completion scoring, Undo, Restart, and Finish controls.
  - **Tactical Blunders**: middlegame blunder drills integrated into the same SM-2 spaced-repetition queue.

## Optional Settings

- **Lichess Personal API Token** (password-masked): sent as `Authorization: Bearer` during bulk Lichess imports for faster downloads.
- **Local Syzygy Tablebase Path**: probes local `.rtbw`/`.rtbz` files via `chess.syzygy` during Endgame Studies.
- **Lichess Masters Explorer overlay** (opt-in, online): adds Masters DB stats inside `Openings` (LRU cached).
- **Lichess 7-piece Tablebase** (opt-in, online): verifies Endgame Study moves against `tablebase.lichess.ovh` when local Syzygy isn't configured (LRU cached).

## Keyboard Shortcuts (Review view)

| Key | Action |
|---|---|
| `←` / `→` | Step backward / forward |
| `Home` / `↑` | Jump to start |
| `End` / `↓` | Jump to end |
| `Space` | Play / pause auto-replay |
| `K` | Jump to next key moment |
| `R` | Retry move (on inaccuracy / miss / mistake / blunder) |
| `F` | Flip board |
| `Esc` | Exit Retry / Show Line / arrow preview |

## Development & Tests

```bash
# Backend tests (offline mocked HTTP + real Stockfish 19 tests)
cd backend && uv run pytest -v

# Frontend typecheck & production build
cd frontend && npx tsc --noEmit && npm run build
```

## Notes

- Stockfish NNUE is intentionally small and optimized for CPU SIMD (`AVX2`/`BMI2`); native multi-threaded CPU execution is far faster than browser WASM or GPU offloading for Stockfish.
- All games, evaluations, opening transitions, and SM-2 study progress live locally in `data/chess_review.db` (SQLite WAL with versioned `PRAGMA user_version` migrations).
