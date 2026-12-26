"""Game phase segmentation (Opening / Middlegame / Endgame)."""

from __future__ import annotations

import chess

NON_PAWN_VALUES = {
    chess.QUEEN: 9,
    chess.ROOK: 5,
    chess.BISHOP: 3,
    chess.KNIGHT: 3,
}


def non_pawn_material(board: chess.Board) -> int:
    total = 0
    for piece_type, value in NON_PAWN_VALUES.items():
        total += value * (
            len(board.pieces(piece_type, chess.WHITE))
            + len(board.pieces(piece_type, chess.BLACK))
        )
    return total


def major_minor_count(board: chess.Board) -> int:
    count = 0
    for piece_type in NON_PAWN_VALUES:
        count += len(board.pieces(piece_type, chess.WHITE))
        count += len(board.pieces(piece_type, chess.BLACK))
    return count


def _back_rank_undeveloped(board: chess.Board) -> int:
    """Count knights/bishops still on their starting back-rank squares."""
    starts = {
        chess.WHITE: (chess.B1, chess.C1, chess.F1, chess.G1),
        chess.BLACK: (chess.B8, chess.C8, chess.F8, chess.G8),
    }
    count = 0
    for color, squares in starts.items():
        for sq in squares:
            piece = board.piece_at(sq)
            if piece and piece.color == color and piece.piece_type in (chess.KNIGHT, chess.BISHOP):
                count += 1
    return count


def detect_phases(
    boards: list[chess.Board], book_end_ply: int
) -> tuple[int | None, int | None]:
    """Return (middlegame_start_ply, endgame_start_ply).

    `boards` is indexed by ply (0 = startpos, N = after final move).
    """
    n_plies = len(boards) - 1
    if n_plies <= 0:
        return (None, None)

    endgame_start: int | None = None
    for ply in range(1, n_plies + 1):
        b = boards[ply]
        mat = non_pawn_material(b)
        mm = major_minor_count(b)
        queens = len(b.pieces(chess.QUEEN, chess.WHITE)) + len(
            b.pieces(chess.QUEEN, chess.BLACK)
        )
        if mat <= 26 or (queens == 0 and mm <= 6):
            endgame_start = ply
            break

    min_mg = max(10, book_end_ply + 1)
    middlegame_start: int | None = None
    for ply in range(min_mg, n_plies + 1):
        if endgame_start is not None and ply >= endgame_start:
            break
        b = boards[ply]
        if (
            major_minor_count(b) <= 10
            or _back_rank_undeveloped(b) <= 2
            or ply >= 24
        ):
            middlegame_start = ply
            break

    return (middlegame_start, endgame_start)


def ply_phase(
    ply: int, middlegame_start: int | None, endgame_start: int | None
) -> str:
    if endgame_start is not None and ply >= endgame_start:
        return "endgame"
    if middlegame_start is not None and ply >= middlegame_start:
        return "middlegame"
    return "opening"
