"""Deterministic endgame type classifier (11 canonical categories)."""

from __future__ import annotations

import chess

ENDGAME_LABELS: dict[str, str] = {
    "pawn": "Pawn-only",
    "rook": "Rook + Pawn",
    "queen": "Queen + Pawn",
    "opposite_bishops": "Opposite Bishops",
    "same_bishops": "Same-Color Bishops",
    "knight": "Knight + Pawn",
    "bishop_vs_knight": "Bishop vs Knight",
    "minor": "Minor Pieces",
    "rook_minor": "Rook + Minor",
    "heavy": "Queen + Rook",
    "other": "Mixed Endgame",
}


def _square_color(sq: chess.Square) -> int:
    """Return 0 for dark square, 1 for light square."""
    return (chess.square_file(sq) + chess.square_rank(sq)) % 2


def classify_endgame(board: chess.Board) -> str:
    """Classify a chess position into one of 11 canonical endgame categories."""
    wq = len(board.pieces(chess.QUEEN, chess.WHITE))
    bq = len(board.pieces(chess.QUEEN, chess.BLACK))
    wr = len(board.pieces(chess.ROOK, chess.WHITE))
    br = len(board.pieces(chess.ROOK, chess.BLACK))
    wb_sq = list(board.pieces(chess.BISHOP, chess.WHITE))
    bb_sq = list(board.pieces(chess.BISHOP, chess.BLACK))
    wb = len(wb_sq)
    bb = len(bb_sq)
    wn = len(board.pieces(chess.KNIGHT, chess.WHITE))
    bn = len(board.pieces(chess.KNIGHT, chess.BLACK))

    queens = wq + bq
    rooks = wr + br
    bishops = wb + bb
    knights = wn + bn
    minors = bishops + knights

    if queens == 0 and rooks == 0 and minors == 0:
        return "pawn"
    if queens == 0 and minors == 0 and rooks > 0:
        return "rook"
    if rooks == 0 and minors == 0 and queens > 0:
        return "queen"
    if queens == 0 and rooks == 0:
        if knights == 0 and bishops > 0:
            if wb == 1 and bb == 1:
                return (
                    "opposite_bishops"
                    if _square_color(wb_sq[0]) != _square_color(bb_sq[0])
                    else "same_bishops"
                )
            colors = {_square_color(sq) for sq in wb_sq + bb_sq}
            return "same_bishops" if len(colors) == 1 else "minor"
        if bishops == 0 and knights > 0:
            return "knight"
        if (wb > 0 and bn > 0 and wn == 0 and bb == 0) or (
            bb > 0 and wn > 0 and bn == 0 and wb == 0
        ):
            return "bishop_vs_knight"
        return "minor"
    if queens == 0 and rooks > 0 and minors > 0:
        return "rook_minor"
    if queens > 0 and rooks > 0 and minors == 0:
        return "heavy"
    return "other"
