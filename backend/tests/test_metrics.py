"""Unit tests for win%, accuracy, phase segmentation, move classification, and FIDE rating."""

from __future__ import annotations

import chess

from app.classifier import classify_move, is_piece_sacrifice
from app.metrics import (
    aggregate_accuracy,
    capped_cp_loss,
    move_accuracy,
    mover_win_pct,
    score_to_win_pct,
)
from app.phases import detect_phases, ply_phase
from app.rating import estimate_calibrated_fide, estimate_game_fide_rating


def test_win_pct_symmetry_and_mates():
    assert abs(score_to_win_pct(0, None) - 50.0) < 0.01
    w_pos = score_to_win_pct(300, None)
    w_neg = score_to_win_pct(-300, None)
    assert abs((w_pos + w_neg) - 100.0) < 0.01
    assert w_pos > 70.0
    assert score_to_win_pct(None, 3) == 100.0
    assert score_to_win_pct(None, -2) == 0.0
    assert abs(mover_win_pct(75.0, "black") - 25.0) < 0.01


def test_move_accuracy_and_aggregation():
    perfect = move_accuracy(50.0, 50.0)
    assert 99.0 <= perfect <= 100.0
    assert move_accuracy(50.0, 60.0) == move_accuracy(50.0, 50.0)
    blunder = move_accuracy(60.0, 20.0)
    assert 0.0 <= blunder < 30.0

    agg = aggregate_accuracy([100.0, 95.0, 90.0], [50.0, 52.0, 55.0])
    assert agg is not None and 90.0 <= agg <= 100.0
    assert aggregate_accuracy([], []) is None


def test_capped_cp_loss():
    assert capped_cp_loss(100, None, 100, None, "white") == 0.0
    assert capped_cp_loss(100, None, -100, None, "white") == 200.0
    assert capped_cp_loss(-100, None, 150, None, "black") == 250.0
    assert capped_cp_loss(500, None, -900, None, "white") == 500.0


def test_phase_detection():
    # Startpos only (0 moves)
    assert detect_phases([chess.Board()], 0) == (None, None)

    # Opening-to-endgame board sequence
    b_start = chess.Board()
    b_eg = chess.Board("4k3/8/8/8/8/8/4R3/4K3 w - - 0 40")
    boards = [b_start] * 14 + [b_eg] * 4
    mg, eg = detect_phases(boards, book_end_ply=6)
    assert eg == 14
    assert mg is None or mg < eg
    assert ply_phase(3, mg, eg) == "opening"
    assert ply_phase(15, mg, eg) == "endgame"


def test_kasparov_immortal_rook_sacrifice_detection():
    # Position right before 24. Rxd4! in Kasparov - Topalov 1999
    fen = "1r1r4/k7/3q2bQ/pP1P4/3p4/P4RB1/1P4PP/1K1RR3 w - - 0 24"
    # Use the actual game replay to avoid FEN typos
    import io
    import chess.pgn
    from app.importers import SAMPLE_GAMES

    game = chess.pgn.read_game(io.StringIO(SAMPLE_GAMES[0]["pgn"]))
    assert game is not None
    board = game.board()
    for i, mv in enumerate(game.mainline_moves(), start=1):
        if i == 47:  # 24. Rxd4!
            assert board.san(mv) == "Rxd4"
            assert is_piece_sacrifice(board, mv, ["c5d4", "e1e7"])
            cls, is_key, comment = classify_move(
                ply=47,
                side="white",
                board_before=board,
                move=mv,
                san="Rxd4",
                best_move_uci=mv.uci(),
                best_move_san="Rxd4",
                win_before=65.0,
                win_after=65.0,
                cp_loss=0.0,
                pv_gap_win_pct=15.0,
                book_end_ply=10,
                opening_name="Pirc Defense",
                mate_before_white=None,
                mate_after_white=None,
                pv_after_uci=["c5d4", "e1e7"],
            )
            assert cls == "brilliant"
            assert is_key is True
            assert "Sacrifices" in comment
            break
        board.push(mv)


def test_classification_great_miss_blunder():
    board = chess.Board()
    mv = chess.Move.from_uci("e2e4")

    cls_great, key_great, _ = classify_move(
        ply=20,
        side="white",
        board_before=board,
        move=mv,
        san="e4",
        best_move_uci="e2e4",
        best_move_san="e4",
        win_before=55.0,
        win_after=55.0,
        cp_loss=0.0,
        pv_gap_win_pct=16.0,
        book_end_ply=4,
        opening_name=None,
        mate_before_white=None,
        mate_after_white=None,
    )
    assert cls_great == "great" and key_great is True

    cls_miss, _, _ = classify_move(
        ply=22,
        side="white",
        board_before=board,
        move=mv,
        san="e4",
        best_move_uci="d2d4",
        best_move_san="d4",
        win_before=85.0,
        win_after=55.0,
        cp_loss=220.0,
        pv_gap_win_pct=20.0,
        book_end_ply=4,
        opening_name=None,
        mate_before_white=None,
        mate_after_white=None,
    )
    assert cls_miss == "miss"

    cls_blunder, _, _ = classify_move(
        ply=24,
        side="white",
        board_before=board,
        move=mv,
        san="e4",
        best_move_uci="d2d4",
        best_move_san="d4",
        win_before=60.0,
        win_after=25.0,
        cp_loss=300.0,
        pv_gap_win_pct=8.0,
        book_end_ply=4,
        opening_name=None,
        mate_before_white=None,
        mate_after_white=None,
    )
    assert cls_blunder == "blunder"


def test_fide_rating_anchors():
    gm = estimate_game_fide_rating(96.0, 8.0, 0.0, 4.5, 30)
    im = estimate_game_fide_rating(90.0, 18.0, 0.0, 4.5, 30)
    club = estimate_game_fide_rating(83.0, 32.0, 0.02, 4.5, 30)
    inter = estimate_game_fide_rating(76.0, 48.0, 0.05, 4.5, 30)
    novice = estimate_game_fide_rating(50.0, 115.0, 0.18, 4.5, 30)
    assert gm is not None and 2500 <= gm <= 2750
    assert im is not None and 2150 <= im <= 2400
    assert club is not None and 1800 <= club <= 2050
    assert inter is not None and 1500 <= inter <= 1750
    assert novice is not None and 700 <= novice <= 980
    assert gm > im > club > inter > novice

    agg = estimate_calibrated_fide(
        [{"est_fide": 1800, "non_book_moves": 25}, {"est_fide": 1860, "non_book_moves": 25}]
    )
    assert agg["rating"] == 1830
    assert agg["sample_size"] == 2
    assert agg["margin"] is not None
