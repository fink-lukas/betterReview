"""Phase 0 regression tests: PGN dedup, checkmate helpers, OpeningBook single-load, delete-during-analysis, trimmed list."""

from __future__ import annotations

import asyncio
import io
from pathlib import Path
from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient

from app.analyzer import AnalysisCoordinator
from app.db import get_conn, init_db, set_db_path
from app.engine import EngineManager
from app.importers import parse_pgn_text
from app.main import app
from app.openings import OpeningBook
from app.rating import _interp


THREE_GAME_SAME_SITE_PGN = """[Event "Club Championship"]
[Site "Vienna Open"]
[Date "2026.10.01"]
[White "Alice"]
[Black "Bob"]
[Result "1-0"]

1. e4 e5 2. Nf3 Nc6 3. Bb5 a6 1-0

[Event "Club Championship"]
[Site "Vienna Open"]
[Date "2026.10.02"]
[White "Carol"]
[Black "Dave"]
[Result "0-1"]

1. d4 d5 2. c4 e6 3. Nc3 Nf6 0-1

[Event "Club Championship"]
[Site "Vienna Open"]
[Date "2026.10.03"]
[White "Eve"]
[Black "Frank"]
[Result "1/2-1/2"]

1. c4 c5 2. Nc3 Nc6 3. g3 g6 1/2-1/2
"""


def test_multi_game_pgn_same_site_dedup(tmp_path: Path):
    set_db_path(tmp_path / "p0_dedup.db")
    parsed = parse_pgn_text(THREE_GAME_SAME_SITE_PGN)
    assert len(parsed) == 3
    ext_ids = {g["external_id"] for g in parsed}
    assert len(ext_ids) == 3
    assert all(eid.startswith("pgn:") for eid in ext_ids)

    with TestClient(app) as client:
        r1 = client.post(
            "/api/import/pgn",
            json={"pgn": THREE_GAME_SAME_SITE_PGN, "auto_analyze": False},
        )
        assert r1.status_code == 200
        assert r1.json()["created"] == 3
        assert r1.json()["total"] == 3

        # Re-importing the exact same PGN creates 0 duplicates
        r2 = client.post(
            "/api/import/pgn",
            json={"pgn": THREE_GAME_SAME_SITE_PGN, "auto_analyze": False},
        )
        assert r2.status_code == 200
        assert r2.json()["created"] == 0

        # List endpoint returns paginated shape and omits heavy summary & pgn fields
        res = client.get("/api/games").json()
        assert res["total"] == 3
        games = res["items"]
        assert len(games) == 3
        for g in games:
            assert "pgn" not in g
            assert "summary" not in g


def test_specific_game_urls_preserved():
    pgn = """[Event "Rated Blitz"]
[Site "https://lichess.org/AbCdEfGh12"]
[Date "2026.10.05"]
[White "P1"]
[Black "P2"]
[Result "1-0"]

1. e4 e5 1-0

[Event "Live Chess"]
[Site "Chess.com"]
[Link "https://www.chess.com/game/live/123456789"]
[Date "2026.10.05"]
[White "P3"]
[Black "P4"]
[Result "0-1"]

1. d4 d5 0-1
"""
    parsed = parse_pgn_text(pgn)
    assert parsed[0]["external_id"] == "https://lichess.org/AbCdEfGh12"
    assert parsed[1]["external_id"] == "https://www.chess.com/game/live/123456789"


def test_opening_book_loads_once(tmp_path: Path):
    tsv = tmp_path / "a.tsv"
    tsv.write_text("eco\tname\tpgn\nC20\tKing's Pawn\t1. e4 e5\n", encoding="utf-8")

    book = OpeningBook(openings_dir=tmp_path, auto_load=False)
    assert book.load_count == 0
    book.load()
    assert book.load_count == 1
    assert book.count == 1
    # Calling load() again without force=True is a no-op
    book.load()
    assert book.load_count == 1
    book.load(force=True)
    assert book.load_count == 2


def test_rating_interp_ascending_and_descending_tables():
    asc = [(0.0, 100.0), (50.0, 200.0), (100.0, 300.0)]
    desc = [(5.0, 2700.0), (50.0, 1600.0), (150.0, 600.0)]
    assert _interp(-5.0, asc) == 100.0
    assert _interp(25.0, asc) == 150.0
    assert _interp(120.0, asc) == 300.0
    assert _interp(2.0, desc) == 2700.0
    assert _interp(27.5, desc) == 2150.0
    assert _interp(200.0, desc) == 600.0


async def test_delete_during_analysis_does_not_fail_or_leak(tmp_path: Path):
    set_db_path(tmp_path / "p0_race.db")
    init_db()
    with get_conn() as conn:
        conn.execute(
            """
            INSERT INTO games (id, source, pgn, white, black, result, created_at)
            VALUES ('g-del', 'pgn', '1. e4 e5 1-0', 'W', 'B', '1-0', '2026-12-01T00:00:00Z')
            """
        )

    fake_engine = EngineManager()
    fake_engine.engine_name = "MockSF"
    started = asyncio.Event()
    proceed = asyncio.Event()

    async def slow_eval(board, **kwargs):
        started.set()
        await proceed.wait()
        return {
            "eval_cp": 20,
            "mate_in": None,
            "win_pct_white": 52.0,
            "best_move_uci": "e2e4",
            "best_move_san": "e4",
            "pv_lines": [],
            "pv_gap_win_pct": 1.0,
            "depth": 12,
            "nps": 100000,
        }

    book = OpeningBook(openings_dir=tmp_path / "empty_openings", auto_load=False)
    coord = AnalysisCoordinator(fake_engine, book)
    events: list[dict] = []
    sub = coord.subscribe()

    with patch.object(fake_engine, "analyze_position", side_effect=slow_eval):
        await coord.enqueue("g-del")
        await asyncio.wait_for(started.wait(), timeout=2.0)

        # Delete the game row while analysis is mid-flight
        with get_conn() as conn:
            conn.execute("DELETE FROM games WHERE id = 'g-del'")
        coord.remove_game("g-del")
        proceed.set()

        await asyncio.wait_for(coord._queue.join(), timeout=2.0)
        await coord.stop()

    while not sub.empty():
        events.append(sub.get_nowait())

    assert "g-del" not in coord._progress
    assert not any(ev.get("status") == "failed" for ev in events)
