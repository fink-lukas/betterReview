"""Phase 4 tests: Transposition merging, eval enrichment, cycle-free subtree, 1000-game speed, mocked Masters API."""

from __future__ import annotations

import time
from pathlib import Path

import chess
import httpx
from fastapi.testclient import TestClient

from app.db import get_conn, init_db, set_db_path
from app.main import app
from app.opening_tree import (
    _MASTERS_CACHE,
    fetch_lichess_masters,
    index_game_transitions,
)


def _insert_pgn(conn, gid: str, white: str, black: str, result: str, pgn: str, date: str = "2026-06-01", status: str = "pending"):
    conn.execute(
        """
        INSERT INTO games (
            id, source, pgn, white, black, result, date, played_at,
            environment, time_class, status, created_at
        ) VALUES (?, 'pgn', ?, ?, ?, ?, ?, ?, 'online', 'rapid', ?, ?)
        """,
        (gid, pgn, white, black, result, date, f"{date}T12:00:00Z", status, f"{date}T12:00:00Z"),
    )
    index_game_transitions(conn, gid, pgn)


def test_transposition_and_eval_enrichment(tmp_path: Path):
    set_db_path(tmp_path / "p4_trans.db")
    with TestClient(app) as client:
        client.put("/api/settings", json={"my_usernames": ["Hero"]})
        with get_conn() as conn:
            # Game 1: 1. d4 Nf6 2. c4 e6 3. Nc3
            _insert_pgn(conn, "t1", "Hero", "Opp1", "1-0", "1. d4 Nf6 2. c4 e6 3. Nc3 1-0", status="pending")
            # Game 2: 1. c4 e6 2. d4 Nf6 3. Nf3  (transposes at ply 4!)
            _insert_pgn(conn, "t2", "Hero", "Opp2", "0-1", "1. c4 e6 2. d4 Nf6 3. Nf3 0-1", status="completed")
            # Add analyzed eval & mistake on game 2 ply 5 (3. Nf3)
            b = chess.Board()
            for san in ("c4", "e6", "d4", "Nf6", "Nf3"):
                b.push_san(san)
            conn.execute(
                """
                INSERT INTO plies (
                    game_id, ply, move_number, side, uci, san, fen,
                    eval_cp, win_pct_white, classification
                ) VALUES ('t2', 5, 3, 'white', 'g1f3', 'Nf3', ?, -65, 43.0, 'mistake')
                """,
                (b.fen(),),
            )

        target_board = chess.Board()
        for san in ("d4", "Nf6", "c4", "e6"):
            target_board.push_san(san)

        res = client.get(
            "/api/openings/position",
            params={"fen": target_board.fen(), "perspective": "white"},
        )
        assert res.status_code == 200
        data = res.json()
        assert data["summary"]["games"] == 2
        assert data["summary"]["white_wins"] == 1
        assert data["summary"]["black_wins"] == 1
        assert data["summary"]["score_pct"] == 50.0

        moves_by_san = {m["move_san"]: m for m in data["moves"]}
        assert set(moves_by_san.keys()) == {"Nc3", "Nf3"}
        assert moves_by_san["Nc3"]["games"] == 1
        assert moves_by_san["Nc3"]["analyzed_count"] == 0  # unanalyzed game visible!
        assert moves_by_san["Nf3"]["analyzed_count"] == 1
        assert moves_by_san["Nf3"]["avg_eval_cp"] == -65
        assert moves_by_san["Nf3"]["mistake_count"] == 1


def test_subtree_bounds_problem_line_and_cycles(tmp_path: Path):
    set_db_path(tmp_path / "p4_sub.db")
    with TestClient(app) as client:
        client.put("/api/settings", json={"my_usernames": ["Hero"]})
        with get_conn() as conn:
            # 3 games losing after 1. e4 e5 2. Qh5 (problem line!)
            for i in range(3):
                _insert_pgn(conn, f"cyc-{i}", "Hero", f"O{i}", "0-1", "1. e4 e5 2. Qh5 Nc6 3. Qd1 Nb8 4. Qh5 Nc6 0-1")
            # 1 rare line below min_games=2
            _insert_pgn(conn, "rare-1", "Hero", "OR", "1-0", "1. f4 e5 1-0")

        sub = client.get(
            "/api/openings/subtree",
            params={"max_depth": 4, "min_games": 2, "max_nodes": 50, "perspective": "white"},
        ).json()
        assert sub["node_count"] <= 50
        top_moves = {c["move_san"]: c for c in sub["children"]}
        assert "e4" in top_moves
        assert "f4" not in top_moves  # filtered by min_games=2
        assert top_moves["e4"]["is_problem_line"] is True  # 3 games, 0% score


def test_opening_tree_1000_games_performance(tmp_path: Path):
    set_db_path(tmp_path / "p4_perf.db")
    init_db()
    pgns = [
        "1. e4 e5 2. Nf3 Nc6 3. Bb5 a6 4. Ba4 Nf6 5. O-O Be7 1-0",
        "1. d4 d5 2. c4 e6 3. Nc3 Nf6 4. Bg5 Be7 5. e3 O-O 1/2-1/2",
        "1. e4 c5 2. Nf3 d6 3. d4 cxd4 4. Nxd4 Nf6 5. Nc3 a6 0-1",
        "1. c4 e5 2. Nc3 Nf6 3. g3 d5 4. cxd5 Nxd5 5. Bg2 Nb6 1-0",
    ]
    with get_conn() as conn:
        for i in range(1000):
            pgn = pgns[i % len(pgns)]
            _insert_pgn(conn, f"perf-{i}", "Hero", f"Opp{i}", "1-0", pgn, date=f"2026-01-{(i % 28) + 1:02d}")

    with TestClient(app) as client:
        client.put("/api/settings", json={"my_usernames": ["Hero"]})

        t0 = time.perf_counter()
        pos = client.get("/api/openings/position", params={"perspective": "white"})
        pos_ms = (time.perf_counter() - t0) * 1000
        assert pos.status_code == 200
        assert pos.json()["summary"]["games"] == 1000

        t1 = time.perf_counter()
        sub = client.get("/api/openings/subtree", params={"max_depth": 4, "min_games": 5, "perspective": "white"})
        sub_ms = (time.perf_counter() - t1) * 1000
        assert sub.status_code == 200
        assert sub.json()["node_count"] > 0

        assert pos_ms < 250, f"position query too slow: {pos_ms:.1f}ms"
        assert sub_ms < 250, f"subtree query too slow: {sub_ms:.1f}ms"


async def test_masters_proxy_opt_in_and_cache(tmp_path: Path):
    set_db_path(tmp_path / "p4_masters.db")
    init_db()
    _MASTERS_CACHE.clear()

    # Disabled by default
    res_off = await fetch_lichess_masters(chess.STARTING_FEN)
    assert res_off["enabled"] is False
    assert res_off["available"] is False

    # Enable and verify LRU cache hits mocked endpoint only once
    from app.db import update_settings
    update_settings({"use_lichess_explorer": True})

    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(
            200,
            json={
                "white": 100,
                "draws": 200,
                "black": 80,
                "moves": [{"uci": "e2e4", "san": "e4", "white": 50, "draws": 90, "black": 40, "averageRating": 2520}],
            },
        )

    transport = httpx.MockTransport(handler)
    async with httpx.AsyncClient(transport=transport) as client:
        r1 = await fetch_lichess_masters(chess.STARTING_FEN, client=client)
        r2 = await fetch_lichess_masters(chess.STARTING_FEN, client=client)

    assert calls == 1
    assert r1["available"] is True
    assert r1["moves"][0]["san"] == "e4"
    assert r2["white"] == 100
