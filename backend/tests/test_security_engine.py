"""Security and correctness tests for db, metrics, engine validation, and classifier pins."""

from __future__ import annotations

import asyncio
import sqlite3
from pathlib import Path

import chess
import pytest

from app import db
from app.classifier import _detect_hanging_piece_note, classify_move, is_piece_sacrifice
from app.engine import EngineManager
from app.metrics import score_to_win_pct


def test_closing_connection_closes_on_normal_and_exception_exit(tmp_path: Path) -> None:
    prev_path = db.get_db_path()
    db.set_db_path(tmp_path / "test_close.db")
    try:
        with db.get_conn() as conn:
            assert isinstance(conn, sqlite3.Connection)
            assert isinstance(conn, db._ClosingConnection)
            conn.execute("CREATE TABLE items (id INTEGER PRIMARY KEY, name TEXT)")
            conn.execute("INSERT INTO items (name) VALUES ('ok')")

        # Connection must be closed after exiting `with`
        with pytest.raises(sqlite3.ProgrammingError):
            conn.execute("SELECT 1")

        # Changes from clean exit must be committed
        with db.get_conn() as verify_conn:
            rows = verify_conn.execute("SELECT name FROM items").fetchall()
            assert [r["name"] for r in rows] == ["ok"]

        # Exception path must roll back AND close the connection
        with pytest.raises(RuntimeError, match="boom"):
            with db.get_conn() as err_conn:
                err_conn.execute("INSERT INTO items (name) VALUES ('rollback')")
                raise RuntimeError("boom")

        with pytest.raises(sqlite3.ProgrammingError):
            err_conn.execute("SELECT 1")

        with db.get_conn() as verify_conn:
            rows = verify_conn.execute("SELECT name FROM items").fetchall()
            assert [r["name"] for r in rows] == ["ok"]
    finally:
        db.set_db_path(prev_path)


def test_score_to_win_pct_mate_zero() -> None:
    assert score_to_win_pct(10000, 0) == 100.0
    assert score_to_win_pct(-10000, 0) == 0.0
    assert score_to_win_pct(None, 0) == 50.0
    assert score_to_win_pct(0, 0) == 50.0
    assert score_to_win_pct(1, 0) == 100.0
    assert score_to_win_pct(-1, 0) == 0.0


@pytest.mark.parametrize(
    "bad_fen",
    [
        "8/8/8/8/8/8/8/4K3 w - - 0 1",  # missing black king
        "4k3/4R3/8/8/8/8/8/4K3 w - - 0 1",  # opponent already in check
        "4k2P/8/8/8/8/8/8/4K3 w - - 0 1",  # pawn on rank 8
        "not-a-valid-fen",  # malformed FEN
    ],
)
def test_engine_rejects_illegal_fen_without_spawning_stockfish(bad_fen: str) -> None:
    manager = EngineManager(engine_path="/nonexistent/stockfish")

    async def fail_ensure():
        raise AssertionError("ensure_explorer must not be called for illegal FENs")

    manager.ensure_explorer = fail_ensure  # type: ignore[method-assign]

    async def run_checks() -> None:
        with pytest.raises(ValueError):
            await manager.evaluate_single_move(bad_fen, "e1e2")

        with pytest.raises(ValueError):
            async for _ in manager.stream_position(bad_fen):
                pass

    asyncio.run(run_checks())


def test_pinned_attacker_case1_undefended_not_sacrifice() -> None:
    # Black rook on e5 is pinned to Ke8 by White rook on e1 (defended by Kf1).
    # White plays Nd5; Re5 pseudo-attacks d5 but cannot legally capture.
    board = chess.Board("4k3/8/8/4r3/8/2N5/8/4RK2 w - - 0 1")
    move = chess.Move.from_uci("c3d5")
    assert move in board.legal_moves
    assert is_piece_sacrifice(board, move) is False

    board_after = board.copy(stack=False)
    board_after.push(move)
    assert _detect_hanging_piece_note(board_after, chess.WHITE) is None


def test_pinned_attacker_case1_defended_queen_not_sacrifice() -> None:
    # Black bishop on e5 is pinned to Ke8 by White rook on e1.
    # White plays Qd4 defended by c3 pawn; Be5 cannot legally capture Qd4.
    board = chess.Board("4k3/8/8/4b3/8/2P1Q3/8/4RK2 w - - 0 1")
    move = chess.Move.from_uci("e3d4")
    assert move in board.legal_moves
    assert is_piece_sacrifice(board, move) is False

    cls, _, _ = classify_move(
        ply=20,
        side="white",
        board_before=board,
        move=move,
        san=board.san(move),
        best_move_uci=move.uci(),
        best_move_san=board.san(move),
        win_before=65.0,
        win_after=65.0,
        cp_loss=0.0,
        pv_gap_win_pct=10.0,
        book_end_ply=0,
        opening_name=None,
        mate_before_white=None,
        mate_after_white=None,
    )
    assert cls != "brilliant"


def test_pinned_attacker_case3_and_hanging_note() -> None:
    # Moving Be3-d2 leaves the a7-g1 diagonal (dropping defense of Nd4) and
    # uncovers White's Re1 (defended by Kf1), pinning Black's Re4 to Ke8.
    # Because Re4 is pinned, Nd4 is NOT legally capturable.
    pinned_board = chess.Board("4k3/8/8/8/3Nr3/4B3/8/4RK2 w - - 0 1")
    move = chess.Move.from_uci("e3d2")
    assert move in pinned_board.legal_moves
    assert is_piece_sacrifice(pinned_board, move) is False

    after_pinned = pinned_board.copy(stack=False)
    after_pinned.push(move)
    assert _detect_hanging_piece_note(after_pinned, chess.WHITE) is None

    # Control: without White's Re1, Re4 is NOT pinned and can legally capture Nd4.
    unpinned_board = chess.Board("4k3/8/8/8/3Nr3/4B3/8/5K2 w - - 0 1")
    assert is_piece_sacrifice(unpinned_board, move) is True

    after_unpinned = unpinned_board.copy(stack=False)
    after_unpinned.push(move)
    assert _detect_hanging_piece_note(after_unpinned, chess.WHITE) == (
        "Leaves the knight on d4 undefended."
    )


async def test_explorer_recovers_after_stream_cancel_and_preempts_for_study_check():
    """Cancelling stream_position mid-handshake must never wedge evaluate_single_move,
    and evaluate_single_move must preempt an active live stream promptly."""
    import asyncio

    mgr = EngineManager(threads=2, hash_mb=64)
    start_fen = chess.STARTING_FEN
    try:
        # 1. Start and immediately cancel stream_position several times to hit handshake/stream edges
        for delay in (0.001, 0.005, 0.02):
            async def _consume() -> None:
                async for _ in mgr.stream_position(start_fen, multipv=2, max_depth=24):
                    pass

            t = asyncio.create_task(_consume())
            await asyncio.sleep(delay)
            t.cancel()
            try:
                await t
            except asyncio.CancelledError:
                pass

        # 2. Now run evaluate_single_move while another stream is actively running
        stream_started = asyncio.Event()

        async def _active_stream() -> None:
            async for _ in mgr.stream_position(start_fen, multipv=2, max_depth=28):
                stream_started.set()

        bg_stream = asyncio.create_task(_active_stream())
        await asyncio.wait_for(stream_started.wait(), timeout=5.0)

        res = await asyncio.wait_for(
            mgr.evaluate_single_move(start_fen, "a2a3", depth=12),
            timeout=8.0,
        )
        assert res["uci"] == "a2a3"
        assert res["verdict"] in ("best", "excellent", "good", "worse")

        # Background stream should have been preempted and exited cleanly
        await asyncio.wait_for(bg_stream, timeout=3.0)
    finally:
        await mgr.shutdown()
