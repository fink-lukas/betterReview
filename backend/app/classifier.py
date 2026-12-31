"""Move classification (Brilliant, Great, Best, ..., Blunder) and crisp chess commentary."""

from __future__ import annotations

import chess

PIECE_VALUE = {
    chess.PAWN: 1,
    chess.KNIGHT: 3,
    chess.BISHOP: 3,
    chess.ROOK: 5,
    chess.QUEEN: 9,
    chess.KING: 100,
}

PIECE_NAME = {
    chess.PAWN: "pawn",
    chess.KNIGHT: "knight",
    chess.BISHOP: "bishop",
    chess.ROOK: "rook",
    chess.QUEEN: "queen",
    chess.KING: "king",
}


def _material_balance(board: chess.Board, color: chess.Color) -> int:
    total = 0
    for pt, val in PIECE_VALUE.items():
        if pt == chess.KING:
            continue
        total += val * len(board.pieces(pt, color))
        total -= val * len(board.pieces(pt, not color))
    return total


def _least_attacker_value(
    board: chess.Board, square: chess.Square, color: chess.Color
) -> int | None:
    attackers = board.attackers(color, square)
    if not attackers:
        return None
    return min(
        PIECE_VALUE[board.piece_at(sq).piece_type]  # type: ignore[union-attr]
        for sq in attackers
    )


def _is_immediate_recapture(
    board_before: chess.Board, move: chess.Move
) -> bool:
    """True if move captures a piece of equal or higher value."""
    captured = board_before.piece_at(move.to_square)
    moved = board_before.piece_at(move.from_square)
    if board_before.is_en_passant(move):
        return False
    if captured is None or moved is None:
        return False
    return PIECE_VALUE[captured.piece_type] >= PIECE_VALUE[moved.piece_type]


def is_piece_sacrifice(
    board_before: chess.Board,
    move: chess.Move,
    pv_after_uci: list[str] | None = None,
) -> bool:
    """Detect genuine non-pawn piece sacrifices (moved piece or en prise piece)."""
    if _is_immediate_recapture(board_before, move):
        return False

    mover = board_before.turn
    moved_piece = board_before.piece_at(move.from_square)
    if moved_piece is None or moved_piece.piece_type == chess.KING:
        return False

    captured = board_before.piece_at(move.to_square)
    captured_val = (
        1
        if board_before.is_en_passant(move)
        else (PIECE_VALUE[captured.piece_type] if captured else 0)
    )

    board_after = board_before.copy(stack=False)
    board_after.push(move)
    opp = not mover

    # Case 1: The moved non-pawn piece lands on a square where opponent captures favorably
    if moved_piece.piece_type != chess.PAWN:
        moved_val = PIECE_VALUE[moved_piece.piece_type]
        legal_captures = [
            m for m in board_after.legal_moves if m.to_square == move.to_square
        ]
        opp_min_att = min(
            (
                PIECE_VALUE[p.piece_type]
                for m in legal_captures
                if (p := board_after.piece_at(m.from_square)) is not None
            ),
            default=None,
        )
        if opp_min_att is not None:
            defenders = board_after.attackers(mover, move.to_square)
            net_loss = moved_val - captured_val
            if not defenders and net_loss >= 2:
                return True
            if opp_min_att + 2 <= moved_val and net_loss >= 2:
                return True

    # Case 2: Another non-pawn piece of mover is left hanging / en prise and opponent PV takes it
    mat_after = _material_balance(board_after, mover)
    if pv_after_uci:
        sim = board_after.copy(stack=False)
        try:
            opp_reply = chess.Move.from_uci(pv_after_uci[0])
            if opp_reply in sim.legal_moves and sim.is_capture(opp_reply):
                taken = sim.piece_at(opp_reply.to_square)
                if taken and PIECE_VALUE[taken.piece_type] >= 3:
                    sim.push(opp_reply)
                    # Follow mover's recapture if present
                    if len(pv_after_uci) > 1:
                        mv2 = chess.Move.from_uci(pv_after_uci[1])
                        if mv2 in sim.legal_moves:
                            sim.push(mv2)
                    if mat_after - _material_balance(sim, mover) >= 2:
                        return True
        except ValueError:
            pass

    # Case 3: Newly exposed hanging piece worth >= 3
    capturable_squares = {m.to_square for m in board_after.legal_moves}
    for sq in chess.SQUARES:
        piece = board_after.piece_at(sq)
        if piece is None or piece.color != mover or piece.piece_type in (chess.PAWN, chess.KING):
            continue
        if sq == move.to_square:
            continue
        if sq not in capturable_squares:
            continue
        # Was this square already hanging before?
        was_def = bool(board_before.attackers(mover, sq))
        was_att = _least_attacker_value(board_before, sq, opp)
        is_def = bool(board_after.attackers(mover, sq))
        is_att = _least_attacker_value(board_after, sq, opp)
        pval = PIECE_VALUE[piece.piece_type]
        if is_att is not None and not is_def and (was_def or was_att is None):
            if pval - captured_val >= 2:
                return True

    return False


def _detect_hanging_piece_note(
    board_after: chess.Board, mover: chess.Color
) -> str | None:
    """Short note if mover left a non-pawn piece undefended and attacked."""
    opp = not mover
    worst: tuple[int, str] | None = None
    capturable_squares = {m.to_square for m in board_after.legal_moves}
    for sq in chess.SQUARES:
        piece = board_after.piece_at(sq)
        if piece is None or piece.color != mover or piece.piece_type in (chess.PAWN, chess.KING):
            continue
        if (
            board_after.attackers(opp, sq)
            and not board_after.attackers(mover, sq)
            and sq in capturable_squares
        ):
            val = PIECE_VALUE[piece.piece_type]
            label = f"{PIECE_NAME[piece.piece_type]} on {chess.square_name(sq)}"
            if worst is None or val > worst[0]:
                worst = (val, label)
    if worst is not None:
        return f"Leaves the {worst[1]} undefended."
    return None


def _mover_mate(mate_in_white: int | None, side: str) -> int | None:
    """Convert White-POV mate score to mover POV (positive = mover delivers mate)."""
    if mate_in_white is None:
        return None
    return mate_in_white if side == "white" else -mate_in_white


def classify_move(
    *,
    ply: int,
    side: str,
    board_before: chess.Board,
    move: chess.Move,
    san: str,
    best_move_uci: str | None,
    best_move_san: str | None,
    win_before: float,
    win_after: float,
    cp_loss: float,
    pv_gap_win_pct: float,
    book_end_ply: int,
    opening_name: str | None,
    mate_before_white: int | None,
    mate_after_white: int | None,
    pv_after_uci: list[str] | None = None,
    clock_seconds: float | None = None,
    is_turning_point: bool = False,
) -> tuple[str, bool, str]:
    """Return (classification, is_key_moment, comment)."""
    win_drop = max(0.0, win_before - win_after)
    mate_before = _mover_mate(mate_before_white, side)
    mate_after = _mover_mate(mate_after_white, side)

    board_after = board_before.copy(stack=False)
    board_after.push(move)

    missed_mate = mate_before is not None and mate_before > 0 and (
        mate_after is None or mate_after < 0
    )
    allowed_mate = (
        mate_after is not None
        and mate_after < 0
        and (mate_before is None or mate_before > -1)
    )
    delivered_checkmate = board_after.is_checkmate()

    classification: str
    if delivered_checkmate:
        classification = "best"
    elif ply <= book_end_ply and win_drop <= 5.0:
        classification = "book"
    elif (
        win_drop <= 1.2
        and win_before < 90.0
        and win_after >= 40.0
        and (pv_gap_win_pct >= 3.5 or win_after >= 60.0)
        and is_piece_sacrifice(board_before, move, pv_after_uci)
    ):
        classification = "brilliant"
    elif (
        win_drop <= 1.2
        and pv_gap_win_pct >= 12.0
        and 10.0 <= win_before <= 92.0
    ):
        classification = "great"
    elif move.uci() == best_move_uci or (win_drop <= 0.5 and cp_loss <= 5.0):
        classification = "best"
    elif win_drop <= 2.0:
        classification = "excellent"
    elif win_drop <= 5.0:
        classification = "good"
    elif allowed_mate and win_before >= 25.0:
        classification = "blunder"
    elif missed_mate and win_drop > 10.0 and win_after >= 45.0:
        classification = "miss"
    elif win_drop > 10.0 and win_before >= 75.0 and pv_gap_win_pct >= 10.0 and win_after >= 45.0:
        classification = "miss"
    elif win_drop <= 10.0:
        classification = "inaccuracy"
    elif win_drop <= 20.0:
        classification = "mistake"
    else:
        classification = "blunder"

    is_key_moment = classification in {"brilliant", "great", "miss", "mistake", "blunder"} or (
        is_turning_point and classification == "inaccuracy"
    )

    comment = _build_comment(
        classification=classification,
        san=san,
        best_move_san=best_move_san,
        opening_name=opening_name,
        mate_before=mate_before,
        mate_after=mate_after,
        win_drop=win_drop,
        board_after=board_after,
        mover=board_before.turn,
        delivered_checkmate=delivered_checkmate,
        missed_mate=missed_mate,
        allowed_mate=allowed_mate,
        clock_seconds=clock_seconds,
    )
    return (classification, is_key_moment, comment)


def _build_comment(
    *,
    classification: str,
    san: str,
    best_move_san: str | None,
    opening_name: str | None,
    mate_before: int | None,
    mate_after: int | None,
    win_drop: float,
    board_after: chess.Board,
    mover: chess.Color,
    delivered_checkmate: bool,
    missed_mate: bool,
    allowed_mate: bool,
    clock_seconds: float | None,
) -> str:
    if delivered_checkmate:
        return f"Checkmate with {san}."

    best_hint = f" {best_move_san} was best." if best_move_san and best_move_san != san else ""

    if classification == "book":
        return f"Theory: {opening_name}." if opening_name else "Standard opening theory."
    if classification == "brilliant":
        return "Sacrifices material for a decisive tactical or positional advantage."
    if classification == "great":
        return "The only strong move — finds the critical idea in a sharp position."
    if classification == "best":
        return "Best move in the position."
    if classification == "excellent":
        return f"Very strong move, keeping the position intact."
    if classification == "good":
        return f"Solid choice with minimal evaluation drop.{best_hint if win_drop >= 3.0 else ''}"

    parts: list[str] = []
    if classification == "inaccuracy":
        parts.append(f"Small inaccuracy (-{win_drop:.1f}% win chances).")
        if best_move_san and best_move_san != san:
            parts.append(f"{best_move_san} keeps better control.")
    elif classification == "miss":
        if missed_mate and mate_before is not None:
            parts.append(f"Misses forced mate in {mate_before} with {best_move_san or 'a forcing move'}.")
        elif best_move_san and best_move_san != san:
            parts.append(f"Misses a strong chance with {best_move_san}.")
        else:
            parts.append("Misses a big opportunity to press the advantage.")
    elif classification == "mistake":
        hanging = _detect_hanging_piece_note(board_after, mover)
        if hanging:
            parts.append(hanging)
        else:
            parts.append(f"Mistake dropping {win_drop:.1f}% win chances.")
        if best_move_san and best_move_san != san:
            parts.append(f"{best_move_san} was stronger.")
    else:  # blunder
        if allowed_mate and mate_after is not None:
            parts.append(f"Allows forced mate in {abs(mate_after)}.")
        else:
            hanging = _detect_hanging_piece_note(board_after, mover)
            if hanging:
                parts.append(hanging)
            else:
                parts.append(f"Blunder swinging {win_drop:.1f}% win chances.")
        if best_move_san and best_move_san != san:
            parts.append(f"{best_move_san} was required.")

    if clock_seconds is not None and clock_seconds < 20.0 and classification in {"mistake", "blunder"}:
        parts.append(f"(Played with {int(round(clock_seconds))}s left.)")

    return " ".join(parts)
