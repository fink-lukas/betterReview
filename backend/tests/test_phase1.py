"""Phase 1 tests: Schema v2 migrations, real DB copy upgrade, time controls, environment, PATCH, and Insights filter."""

from __future__ import annotations

import shutil
from pathlib import Path

from fastapi.testclient import TestClient

from app.backfill import backfill_game_metadata, backfill_opening_transitions
from app.db import get_conn, get_schema_version, init_db, set_db_path
from app.importers import detect_environment, normalize_played_at, parse_time_control
from app.main import app


def test_time_control_and_environment_parsing():
    assert parse_time_control("40/5400+30:1800+30") == ("classical", 30)
    assert parse_time_control("1/259200") == ("correspondence", 0)
    assert parse_time_control("600+0") == ("rapid", 0)
    assert parse_time_control("180+2") == ("blitz", 2)
    assert parse_time_control("60+0") == ("bullet", 0)

    assert detect_environment("chesscom", "Chess.com") == "online"
    assert detect_environment("lichess", "https://lichess.org/abc") == "online"
    assert detect_environment("pgn", "Chess.com", "Live Chess") == "online"
    assert detect_environment("pgn", "Vienna Open", "Round 3") == "otb"

    assert normalize_played_at("2026.10.12", "14:05:33") == "2026-10-12T14:05:33Z"
    assert normalize_played_at("2026.10.12", None) == "2026-10-12T00:00:00Z"
    assert normalize_played_at("????.??.??", None, fallback_iso="fallback") == "fallback"


def test_v1_to_v2_migration_and_backfill(tmp_path: Path):
    db_file = tmp_path / "v1_upgrade.db"
    set_db_path(db_file)
    # Create a legacy v0/v1 schema manually
    with get_conn() as conn:
        conn.executescript(
            """
            CREATE TABLE settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
            CREATE TABLE games (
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
            CREATE TABLE plies (
                game_id TEXT NOT NULL, ply INTEGER NOT NULL, move_number INTEGER,
                side TEXT, uci TEXT, san TEXT, fen TEXT NOT NULL, eval_cp INTEGER,
                mate_in INTEGER, win_pct_white REAL, best_move_uci TEXT, best_move_san TEXT,
                best_eval_cp INTEGER, best_mate_in INTEGER, pv_json TEXT, pv_gap_win_pct REAL,
                win_drop REAL, cp_loss REAL, accuracy REAL, phase TEXT, classification TEXT,
                comment TEXT, is_key_moment INTEGER NOT NULL DEFAULT 0, clock_seconds REAL,
                time_spent_seconds REAL, depth INTEGER, PRIMARY KEY (game_id, ply)
            );
            CREATE TABLE puzzle_progress (
                game_id TEXT NOT NULL, ply INTEGER NOT NULL, solved INTEGER NOT NULL DEFAULT 0,
                attempts INTEGER NOT NULL DEFAULT 0, last_attempted_at TEXT,
                PRIMARY KEY (game_id, ply)
            );
            INSERT INTO games (
                id, source, pgn, white, black, result, date, time_control, time_class,
                status, created_at, summary_json
            ) VALUES (
                'legacy-1', 'pgn',
                '[Event "Club Open"]\n[Site "Graz"]\n[Date "2026.05.10"]\n[TimeControl "40/5400+30:1800+30"]\n[White "Me"]\n[Black "Opp"]\n[Result "1-0"]\n\n1. e4 e5 2. Nf3 Nc6 3. Bb5 1-0',
                'Me', 'Opp', '1-0', '2026.05.10', '40/5400+30:1800+30', 'classical',
                'completed', '2026-05-11T00:00:00Z',
                '{"white":{"counts":{"blunder":1,"mistake":2,"brilliant":1}},"black":{"counts":{"blunder":3,"mistake":0,"brilliant":0}}}'
            );
            PRAGMA user_version = 0;
            """
        )

    init_db()
    assert get_schema_version() == 2
    backfill_game_metadata()
    n_ot = backfill_opening_transitions()
    assert n_ot == 1

    with get_conn() as conn:
        g = conn.execute("SELECT * FROM games WHERE id = 'legacy-1'").fetchone()
        assert g["environment"] == "otb"
        assert g["played_at"] == "2026-05-10T00:00:00Z"
        assert g["event"] == "Club Open"
        assert g["site"] == "Graz"
        assert g["white_blunders"] == 1
        assert g["white_mistakes"] == 2
        assert g["white_brilliants"] == 1
        assert g["black_blunders"] == 3
        ot_count = conn.execute("SELECT count(*) FROM opening_transitions WHERE game_id = 'legacy-1'").fetchone()[0]
        assert ot_count == 5

    # Idempotent second run
    init_db()
    assert get_schema_version() == 2


def test_real_db_copy_migration(tmp_path: Path):
    real_db = Path("/home/lukas/Projects/ChessGameReview/data/chess_review.db")
    if not real_db.exists():
        return
    copy_db = tmp_path / "real_copy.db"
    shutil.copy2(real_db, copy_db)
    for suffix in ("-wal", "-shm"):
        sidecar = Path(str(real_db) + suffix)
        if sidecar.exists():
            shutil.copy2(sidecar, Path(str(copy_db) + suffix))

    set_db_path(copy_db)
    with get_conn() as conn:
        before_games = conn.execute("SELECT count(*) FROM games").fetchone()[0]
        before_plies = conn.execute("SELECT count(*) FROM plies").fetchone()[0]

    init_db()
    assert get_schema_version() == 2
    backfill_game_metadata()
    backfill_opening_transitions()

    with get_conn() as conn:
        after_games = conn.execute("SELECT count(*) FROM games").fetchone()[0]
        after_plies = conn.execute("SELECT count(*) FROM plies").fetchone()[0]
        assert after_games == before_games
        assert after_plies == before_plies
        null_played = conn.execute("SELECT count(*) FROM games WHERE played_at IS NULL").fetchone()[0]
        assert null_played == 0
        ot_rows = conn.execute("SELECT count(*) FROM opening_transitions").fetchone()[0]
        assert ot_rows > 0


def test_patch_game_and_insights_env_filter(tmp_path: Path):
    set_db_path(tmp_path / "p1_api.db")
    with TestClient(app) as client:
        pgn_otb = """[Event "Local Cup"]
[Site "Vienna"]
[Date "2026.06.01"]
[White "Hero"]
[Black "Villain"]
[Result "1-0"]

1. e4 e5 2. Nf3 Nc6 3. Bb5 a6 1-0
"""
        r = client.post(
            "/api/import/pgn",
            json={"pgn": pgn_otb, "auto_analyze": False, "environment": "otb"},
        )
        assert r.status_code == 200
        gid = r.json()["game_ids"][0]

        g = client.get(f"/api/games/{gid}").json()
        assert g["environment"] == "otb"
        assert g["eco"] is not None  # Immediate ECO lookup on unanalyzed import!

        patched = client.patch(
            f"/api/games/{gid}",
            json={"is_starred": True, "tags": ["favorite", "ruy-lopez"], "notes": "Clean game"},
        )
        assert patched.status_code == 200
        pg = patched.json()
        assert pg["is_starred"] is True
        assert pg["tags"] == ["favorite", "ruy-lopez"]
        assert pg["notes"] == "Clean game"

        # Mark completed so Insights sees it
        with get_conn() as conn:
            conn.execute(
                "UPDATE games SET status='completed', summary_json='{\"white\":{\"accuracy\":90,\"acpl\":15,\"est_fide\":2200,\"non_book_moves\":10,\"counts\":{},\"phases\":{}}}' WHERE id=?",
                (gid,),
            )

        ins_otb = client.get("/api/insights", params={"player": "Hero", "environment": "otb"}).json()
        ins_online = client.get("/api/insights", params={"player": "Hero", "environment": "online"}).json()
        assert ins_otb["games_analyzed"] == 1
        assert ins_online["games_analyzed"] == 0
