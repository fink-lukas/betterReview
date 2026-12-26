"""Phase 5 tests: All 11 endgame categories, opening clustering, SM-2 scheduling, tablebase fallback/mock, and real Stockfish endgame play-out."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

import chess
import httpx
from fastapi.testclient import TestClient

from app.db import get_conn, init_db, set_db_path
from app.endgames import classify_endgame
from app.main import app
from app.studies import compute_sm2_update, get_studies
from app.tablebase import _TB_CACHE, probe_tablebase


def test_classify_all_11_endgame_categories():
    assert classify_endgame(chess.Board("4k3/8/8/4P3/8/8/8/4K3 w - - 0 1")) == "pawn"
    assert classify_endgame(chess.Board("4k3/8/8/8/8/8/4R3/4K3 w - - 0 1")) == "rook"
    assert classify_endgame(chess.Board("4k3/8/8/8/8/8/4Q3/4K3 w - - 0 1")) == "queen"
    # Opposite-colored bishops: c1 (dark=2+0=2 even) vs c8 (light=2+7=9 odd)
    assert classify_endgame(chess.Board("2b1k3/8/8/8/8/8/8/2B1K3 w - - 0 1")) == "opposite_bishops"
    # Same-colored bishops: c1 (dark) vs d2 (dark=3+1=4 even)
    assert classify_endgame(chess.Board("4k3/8/8/8/8/8/3b4/2B1K3 w - - 0 1")) == "same_bishops"
    assert classify_endgame(chess.Board("4k3/8/8/8/8/8/4N3/4K3 w - - 0 1")) == "knight"
    assert classify_endgame(chess.Board("4k3/8/8/8/8/3n4/4B3/4K3 w - - 0 1")) == "bishop_vs_knight"
    assert classify_endgame(chess.Board("4k3/8/8/8/8/3n4/2BN4/4K3 w - - 0 1")) == "minor"
    assert classify_endgame(chess.Board("4k3/8/8/8/8/4N3/4R3/4K3 w - - 0 1")) == "rook_minor"
    assert classify_endgame(chess.Board("4k3/8/8/8/8/4Q3/4R3/4K3 w - - 0 1")) == "heavy"
    assert classify_endgame(chess.Board("4k3/8/8/8/8/4N3/4Q3/4K3 w - - 0 1")) == "other"


def test_sm2_scheduling_outcomes():
    now = datetime(2026, 6, 1, 12, 0, tzinfo=timezone.utc)
    # First clean solve -> interval 1d, rep 1, ef 2.6
    u1 = compute_sm2_update(outcome="clean", now=now)
    assert u1["repetitions"] == 1
    assert u1["interval_days"] == 1.0
    assert u1["ease_factor"] == 2.6
    assert u1["solved"] == 1

    # Second clean solve -> interval 3d, rep 2, ef 2.7
    u2 = compute_sm2_update(
        ease_factor=u1["ease_factor"],
        interval_days=u1["interval_days"],
        repetitions=u1["repetitions"],
        outcome="clean",
        now=now,
    )
    assert u2["repetitions"] == 2
    assert u2["interval_days"] == 3.0
    assert u2["ease_factor"] == 2.7

    # Third clean solve -> interval 3.0 * 2.7 = 8.1d
    u3 = compute_sm2_update(
        ease_factor=u2["ease_factor"],
        interval_days=u2["interval_days"],
        repetitions=u2["repetitions"],
        outcome="clean",
        now=now,
    )
    assert u3["interval_days"] == 8.1

    # Solved with retry -> interval * 0.8 (min 1.0), ef - 0.1
    ur = compute_sm2_update(ease_factor=2.5, interval_days=10.0, repetitions=3, outcome="retry", now=now)
    assert ur["interval_days"] == 8.0
    assert ur["ease_factor"] == 2.4
    assert ur["solved"] == 1

    # Fail -> reset reps, increment lapses, 12h interval (0.5d), ef - 0.2
    uf = compute_sm2_update(ease_factor=2.5, interval_days=10.0, repetitions=3, lapses=1, outcome="fail", now=now)
    assert uf["repetitions"] == 0
    assert uf["lapses"] == 2
    assert uf["interval_days"] == 0.5
    assert uf["ease_factor"] == 2.3
    assert uf["solved"] == 0


def test_opening_study_clustering_and_ranking(tmp_path: Path):
    set_db_path(tmp_path / "p5_open.db")
    init_db()
    with get_conn() as conn:
        for i, gid in enumerate(("og1", "og2", "og3")):
            conn.execute(
                """
                INSERT INTO games (
                    id, source, pgn, white, black, result, date, played_at,
                    environment, time_class, eco, opening_name, book_end_ply, status, created_at
                ) VALUES (?, 'pgn', '1. e4 e5 1-0', 'Hero', 'Opp', '0-1', '2026-06-01', '2026-06-01T12:00:00Z',
                          'online', 'rapid', 'C20', 'Open Game', 2, 'completed', '2026-06-01T12:00:00Z')
                """,
                (gid,),
            )
            fen_before = "rnbqkbnr/pppp1ppp/8/4p3/4P3/8/PPPP1PPP/RNBQKBNR w KQkq - 0 2"
            conn.execute(
                """
                INSERT INTO plies (game_id, ply, move_number, side, fen, win_pct_white, pv_json)
                VALUES (?, 2, 1, 'black', ?, 50.0, '[{"uci_line":["g1f3","b8c6","f1b5","a7a6"]}]')
                """,
                (gid, fen_before),
            )
            conn.execute(
                """
                INSERT INTO plies (
                    game_id, ply, move_number, side, uci, san, fen, eval_cp, win_pct_white,
                    best_move_uci, best_move_san, win_drop, phase, classification, comment
                ) VALUES (?, 3, 2, 'white', 'd1h5', 'Qh5', ?, -150, 35.0, 'g1f3', 'Nf3', ?, 'opening', 'mistake', 'Mistake')
                """,
                (gid, fen_before, 10.0 + i * 2),
            )

    res = get_studies(player="Hero")
    assert len(res["opening_studies"]) == 1  # All 3 games clustered into 1 card by epd()!
    card = res["opening_studies"][0]
    assert card["occurrences"] == 3
    assert card["common_mistake_san"] == "Qh5"
    assert card["avg_win_drop"] == 12.0
    assert card["impact_score"] >= 36.0
    assert len(card["training_line"]) == 3  # Nf3 -> Nc6 -> Bb5


async def test_tablebase_fallback_and_mock():
    _TB_CACHE.clear()
    # Unconfigured & disabled -> graceful unavailable
    r_off = await probe_tablebase("4k3/8/8/8/8/8/4R3/4K3 w - - 0 1")
    assert r_off["available"] is False

    # Mocked Lichess 7-piece tablebase
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "category": "win",
                "dtz": 15,
                "moves": [{"uci": "e2e8", "san": "Re8+"}],
            },
        )

    transport = httpx.MockTransport(handler)
    async with httpx.AsyncClient(transport=transport) as client:
        r_tb = await probe_tablebase(
            "4k3/8/8/8/8/8/4R3/4K3 w - - 0 1",
            use_lichess_tablebase=True,
            client=client,
        )
    assert r_tb["available"] is True
    assert r_tb["source"] == "lichess"
    assert r_tb["category"] == "win"
    assert r_tb["best_move_san"] == "Re8+"


def test_real_stockfish_endgame_step_endpoint(tmp_path: Path):
    set_db_path(tmp_path / "p5_sf_eg.db")
    with TestClient(app) as client:
        # Legal K+R vs K position: White Ke5, Rh4 vs Black Kg6
        fen = "8/8/6k1/4K3/7R/8/8/8 w - - 0 40"
        good = client.post(
            "/api/studies/endgame/step",
            json={"fen": fen, "user_uci": "h4f4", "objective": "convert", "difficulty": "club"},
        )
        assert good.status_code == 200
        gd = good.json()
        assert gd["verdict"] == "ok"
        assert gd["reply_uci"] is not None
        assert gd["fen_after_reply"] is not None

        # Blunder: 1. Rh6+?? hangs the rook to 1... Kxh6 -> bare K vs K draw (win_drop = 50%)
        bl = client.post(
            "/api/studies/endgame/step",
            json={"fen": fen, "user_uci": "h4h6", "objective": "convert", "difficulty": "club"},
        )
        assert bl.status_code == 200
        bd = bl.json()
        assert bd["verdict"] == "mistake"
        assert bd["best_san"] is not None

        # Illegal FEN returns 400 cleanly instead of crashing engine
        bad_fen = client.post(
            "/api/studies/endgame/step",
            json={"fen": "8/R3k3/8/4K3/4P3/8/8/8 w - - 0 40", "user_uci": "a7e7", "objective": "convert", "difficulty": "club"},
        )
        assert bad_fen.status_code == 400
