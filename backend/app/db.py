"""SQLite persistence layer (WAL mode) with versioned idempotent migrations."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any

from .config import DATA_DIR, DB_PATH, default_settings

_CURRENT_DB_PATH: Path = DB_PATH
SCHEMA_VERSION = 2


def set_db_path(path: Path) -> None:
    """Override DB path (used by tests)."""
    global _CURRENT_DB_PATH
    _CURRENT_DB_PATH = path


def get_db_path() -> Path:
    return _CURRENT_DB_PATH


class _ClosingConnection(sqlite3.Connection):
    """sqlite3.Connection subclass that deterministically closes on context exit."""

    def __exit__(self, exc_type: Any, exc_val: Any, exc_tb: Any) -> Any:
        try:
            return super().__exit__(exc_type, exc_val, exc_tb)
        finally:
            self.close()


def get_conn() -> sqlite3.Connection:
    path = get_db_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path), timeout=30.0, factory=_ClosingConnection)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA foreign_keys=ON;")
    conn.execute("PRAGMA busy_timeout=5000;")
    return conn


def _table_columns(conn: sqlite3.Connection, table: str) -> set[str]:
    rows = conn.execute(f"PRAGMA table_info({table})").fetchall()
    return {r["name"] for r in rows}


def _ensure_columns(
    conn: sqlite3.Connection, table: str, columns: list[tuple[str, str]]
) -> None:
    existing = _table_columns(conn, table)
    for col_name, col_def in columns:
        if col_name not in existing:
            conn.execute(f"ALTER TABLE {table} ADD COLUMN {col_name} {col_def}")


def _migrate_v0_to_v1(conn: sqlite3.Connection) -> None:
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS settings (
            key TEXT PRIMARY KEY,
            value TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS games (
            id TEXT PRIMARY KEY,
            source TEXT NOT NULL DEFAULT 'pgn',
            external_id TEXT,
            pgn TEXT NOT NULL,
            white TEXT,
            black TEXT,
            white_elo INTEGER,
            black_elo INTEGER,
            result TEXT,
            date TEXT,
            time_control TEXT,
            time_class TEXT NOT NULL DEFAULT 'unknown',
            eco TEXT,
            opening_name TEXT,
            total_plies INTEGER NOT NULL DEFAULT 0,
            book_end_ply INTEGER NOT NULL DEFAULT 0,
            middlegame_start_ply INTEGER,
            endgame_start_ply INTEGER,
            status TEXT NOT NULL DEFAULT 'pending',
            error_message TEXT,
            analysis_depth INTEGER,
            engine_name TEXT,
            analyzed_at TEXT,
            created_at TEXT NOT NULL,
            white_accuracy REAL,
            black_accuracy REAL,
            white_acpl REAL,
            black_acpl REAL,
            white_est_fide INTEGER,
            black_est_fide INTEGER,
            summary_json TEXT
        );

        CREATE UNIQUE INDEX IF NOT EXISTS idx_games_source_ext
            ON games (source, external_id)
            WHERE external_id IS NOT NULL;

        CREATE INDEX IF NOT EXISTS idx_games_created_at
            ON games (created_at DESC);

        CREATE TABLE IF NOT EXISTS plies (
            game_id TEXT NOT NULL REFERENCES games(id) ON DELETE CASCADE,
            ply INTEGER NOT NULL,
            move_number INTEGER,
            side TEXT,
            uci TEXT,
            san TEXT,
            fen TEXT NOT NULL,
            eval_cp INTEGER,
            mate_in INTEGER,
            win_pct_white REAL,
            best_move_uci TEXT,
            best_move_san TEXT,
            best_eval_cp INTEGER,
            best_mate_in INTEGER,
            pv_json TEXT,
            pv_gap_win_pct REAL,
            win_drop REAL,
            cp_loss REAL,
            accuracy REAL,
            phase TEXT,
            classification TEXT,
            comment TEXT,
            is_key_moment INTEGER NOT NULL DEFAULT 0,
            clock_seconds REAL,
            time_spent_seconds REAL,
            depth INTEGER,
            PRIMARY KEY (game_id, ply)
        );

        CREATE TABLE IF NOT EXISTS puzzle_progress (
            game_id TEXT NOT NULL REFERENCES games(id) ON DELETE CASCADE,
            ply INTEGER NOT NULL,
            solved INTEGER NOT NULL DEFAULT 0,
            attempts INTEGER NOT NULL DEFAULT 0,
            last_attempted_at TEXT,
            PRIMARY KEY (game_id, ply)
        );
        """
    )
    conn.execute("PRAGMA user_version = 1;")


def _migrate_v1_to_v2(conn: sqlite3.Connection) -> None:
    _ensure_columns(
        conn,
        "games",
        [
            ("environment", "TEXT NOT NULL DEFAULT 'online'"),
            ("played_at", "TEXT"),
            ("event", "TEXT"),
            ("site", "TEXT"),
            ("round", "TEXT"),
            ("termination", "TEXT"),
            ("white_blunders", "INTEGER"),
            ("black_blunders", "INTEGER"),
            ("white_mistakes", "INTEGER"),
            ("black_mistakes", "INTEGER"),
            ("white_brilliants", "INTEGER"),
            ("black_brilliants", "INTEGER"),
            ("endgame_type", "TEXT"),
            ("is_starred", "INTEGER NOT NULL DEFAULT 0"),
            ("tags_json", "TEXT NOT NULL DEFAULT '[]'"),
            ("notes", "TEXT NOT NULL DEFAULT ''"),
        ],
    )

    conn.executescript(
        """
        CREATE INDEX IF NOT EXISTS idx_games_played_at
            ON games (played_at DESC, created_at DESC);
        CREATE INDEX IF NOT EXISTS idx_games_env_status
            ON games (environment, status);
        CREATE INDEX IF NOT EXISTS idx_games_time_class
            ON games (time_class);
        CREATE INDEX IF NOT EXISTS idx_games_eco
            ON games (eco);
        CREATE INDEX IF NOT EXISTS idx_games_starred
            ON games (is_starred);

        CREATE TABLE IF NOT EXISTS opening_transitions (
            game_id TEXT NOT NULL REFERENCES games(id) ON DELETE CASCADE,
            ply INTEGER NOT NULL,
            position_key TEXT NOT NULL,
            next_position_key TEXT NOT NULL,
            move_uci TEXT NOT NULL,
            move_san TEXT NOT NULL,
            side TEXT NOT NULL,
            PRIMARY KEY (game_id, ply)
        );

        CREATE INDEX IF NOT EXISTS idx_ot_pos ON opening_transitions (position_key);
        CREATE INDEX IF NOT EXISTS idx_ot_next_pos ON opening_transitions (next_position_key);
        CREATE INDEX IF NOT EXISTS idx_ot_game ON opening_transitions (game_id);
        """
    )

    _ensure_columns(
        conn,
        "puzzle_progress",
        [
            ("card_type", "TEXT NOT NULL DEFAULT 'tactic'"),
            ("position_key", "TEXT"),
            ("ease_factor", "REAL NOT NULL DEFAULT 2.5"),
            ("interval_days", "REAL NOT NULL DEFAULT 0.0"),
            ("repetitions", "INTEGER NOT NULL DEFAULT 0"),
            ("lapses", "INTEGER NOT NULL DEFAULT 0"),
            ("next_review_at", "TEXT"),
        ],
    )

    conn.execute("PRAGMA user_version = 2;")


_MIGRATIONS = [
    (1, _migrate_v0_to_v1),
    (2, _migrate_v1_to_v2),
]


def get_schema_version() -> int:
    with get_conn() as conn:
        return int(conn.execute("PRAGMA user_version;").fetchone()[0])


def init_db() -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    with get_conn() as conn:
        current = int(conn.execute("PRAGMA user_version;").fetchone()[0])
        for target_ver, migrate_fn in _MIGRATIONS:
            if current < target_ver:
                migrate_fn(conn)
                current = target_ver

        # Seed default settings if absent
        defaults = default_settings()
        for k, v in defaults.items():
            conn.execute(
                "INSERT OR IGNORE INTO settings (key, value) VALUES (?, ?)",
                (k, json.dumps(v)),
            )


def get_settings() -> dict[str, Any]:
    out = default_settings()
    with get_conn() as conn:
        rows = conn.execute("SELECT key, value FROM settings").fetchall()
    for row in rows:
        try:
            out[row["key"]] = json.loads(row["value"])
        except (TypeError, json.JSONDecodeError):
            out[row["key"]] = row["value"]
    return out


def update_settings(patch: dict[str, Any]) -> dict[str, Any]:
    allowed = set(default_settings().keys())
    with get_conn() as conn:
        for k, v in patch.items():
            if k not in allowed:
                continue
            conn.execute(
                "INSERT INTO settings (key, value) VALUES (?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (k, json.dumps(v)),
            )
    return get_settings()
