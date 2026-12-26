"""Optional Syzygy local tablebase and Lichess 7-piece online tablebase probe."""

from __future__ import annotations

from collections import OrderedDict
from pathlib import Path
from typing import Any

import chess
import chess.syzygy
import httpx

_TB_CACHE: OrderedDict[str, dict[str, Any]] = OrderedDict()
_TB_CACHE_MAX = 500


def _empty_result() -> dict[str, Any]:
    return {
        "available": False,
        "source": None,
        "wdl": None,
        "dtz": None,
        "category": None,
        "best_move_uci": None,
        "best_move_san": None,
    }


def _piece_count(board: chess.Board) -> int:
    return bin(board.occupied).count("1")


def _wdl_to_category(wdl: int) -> str:
    if wdl > 0:
        return "win"
    if wdl < 0:
        return "loss"
    return "draw"


def _probe_local_syzygy(board: chess.Board, syzygy_path: str) -> dict[str, Any] | None:
    if not syzygy_path or not syzygy_path.strip():
        return None
    path = Path(syzygy_path.strip())
    if not path.is_dir():
        return None
    try:
        with chess.syzygy.open_tablebase(str(path)) as tb:
            wdl = tb.probe_wdl(board)
            dtz = tb.probe_dtz(board)
            best_move: chess.Move | None = None
            best_score: tuple[int, int] | None = None
            for mv in board.legal_moves:
                board.push(mv)
                try:
                    opp_wdl = tb.probe_wdl(board)
                    opp_dtz = tb.probe_dtz(board)
                    # From mover POV: negate opponent WDL; prefer winning faster or drawing longer
                    cand_wdl = -opp_wdl
                    cand_key = (
                        cand_wdl,
                        -abs(opp_dtz) if cand_wdl > 0 else abs(opp_dtz),
                    )
                    if best_score is None or cand_key > best_score:
                        best_score = cand_key
                        best_move = mv
                except Exception:
                    pass
                finally:
                    board.pop()
            return {
                "available": True,
                "source": "syzygy",
                "wdl": int(wdl),
                "dtz": int(dtz),
                "category": _wdl_to_category(int(wdl)),
                "best_move_uci": best_move.uci() if best_move else None,
                "best_move_san": board.san(best_move) if best_move else None,
            }
    except Exception:
        return None


async def probe_tablebase(
    fen: str,
    syzygy_path: str = "",
    use_lichess_tablebase: bool = False,
    *,
    client: httpx.AsyncClient | None = None,
) -> dict[str, Any]:
    """Probe local Syzygy or opt-in Lichess 7-piece tablebase; never raises."""
    try:
        board = chess.Board(fen)
    except ValueError:
        return _empty_result()

    if _piece_count(board) > 7 or board.is_game_over(claim_draw=False):
        return _empty_result()

    local_hit = _probe_local_syzygy(board, syzygy_path)
    if local_hit is not None:
        return local_hit

    if not use_lichess_tablebase:
        return _empty_result()

    cache_key = board.fen()
    if cache_key in _TB_CACHE:
        _TB_CACHE.move_to_end(cache_key)
        return _TB_CACHE[cache_key]

    owns = client is None
    if owns:
        client = httpx.AsyncClient(headers={"User-Agent": "ChessReviewLocal/1.0"}, timeout=6.0)
    assert client is not None
    try:
        resp = await client.get(
            "https://tablebase.lichess.ovh/standard",
            params={"fen": cache_key},
        )
        if resp.status_code != 200:
            return _empty_result()
        raw = resp.json()
        raw_cat = str(raw.get("category") or "").lower()
        if "win" in raw_cat and "cursed" not in raw_cat:
            category = "win"
            wdl = 2
        elif "loss" in raw_cat and "blessed" not in raw_cat:
            category = "loss"
            wdl = -2
        else:
            category = "draw"
            wdl = 0
        moves = raw.get("moves") or []
        best_uci = moves[0].get("uci") if moves else None
        best_san = moves[0].get("san") if moves else None
        if best_uci and not best_san:
            try:
                best_san = board.san(chess.Move.from_uci(best_uci))
            except Exception:
                pass
        out = {
            "available": True,
            "source": "lichess",
            "wdl": wdl,
            "dtz": raw.get("dtz"),
            "category": category,
            "best_move_uci": best_uci,
            "best_move_san": best_san,
        }
        _TB_CACHE[cache_key] = out
        if len(_TB_CACHE) > _TB_CACHE_MAX:
            _TB_CACHE.popitem(last=False)
        return out
    except Exception:
        return _empty_result()
    finally:
        if owns:
            await client.aclose()
