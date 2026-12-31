"""ECO Opening Book backed by Lichess chess-openings TSV files, with child continuation lookup."""

from __future__ import annotations

import csv
import io
from pathlib import Path
from typing import Any

import chess
import chess.pgn

from .config import OPENINGS_DIR


class OpeningBook:
    """Fast position-key lookup table for ECO codes, names, book depth, and continuations."""

    def __init__(self, openings_dir: Path | None = None, auto_load: bool = False) -> None:
        self.openings_dir = openings_dir or OPENINGS_DIR
        self._positions: dict[str, tuple[str, str]] = {}
        self._continuations: dict[str, dict[str, dict[str, Any]]] = {}
        self.count: int = 0
        self._loaded: bool = False
        self.load_count: int = 0
        if auto_load:
            self.load()

    def load(self, force: bool = False) -> None:
        if self._loaded and not force:
            return
        self._positions.clear()
        self._continuations.clear()
        self.count = 0
        if not self.openings_dir.exists():
            self._loaded = True
            self.load_count += 1
            return

        for tsv_path in sorted(self.openings_dir.glob("*.tsv")):
            try:
                with tsv_path.open(encoding="utf-8") as fh:
                    reader = csv.DictReader(fh, delimiter="\t")
                    for row in reader:
                        eco = (row.get("eco") or "").strip()
                        name = (row.get("name") or "").strip()
                        pgn_str = (row.get("pgn") or "").strip()
                        if not eco or not name or not pgn_str:
                            continue
                        game = chess.pgn.read_game(io.StringIO(pgn_str))
                        if game is None:
                            continue
                        board = game.board()
                        for move in game.mainline_moves():
                            parent_key = board.epd()
                            uci = move.uci()
                            san = board.san(move)
                            board.push(move)
                            child_key = board.epd()
                            edges = self._continuations.setdefault(parent_key, {})
                            if uci not in edges:
                                edges[uci] = {
                                    "move_uci": uci,
                                    "move_san": san,
                                    "next_position_key": child_key,
                                    "eco": eco,
                                    "name": name,
                                }
                        key = board.epd()
                        self._positions[key] = (eco, name)
                        self.count += 1
            except OSError:
                continue
        self._loaded = True
        self.load_count += 1

    def lookup_board(self, board: chess.Board) -> tuple[str, str] | None:
        return self._positions.get(board.epd())

    def lookup_position_key(self, position_key: str) -> tuple[str, str] | None:
        return self._positions.get(position_key)

    def lookup_book_continuations(self, position_key: str) -> list[dict[str, Any]]:
        edges = self._continuations.get(position_key)
        if not edges:
            return []
        return sorted(edges.values(), key=lambda x: (x["eco"], x["move_san"]))

    def match_game_opening(
        self, moves: list[chess.Move], max_plies: int = 30
    ) -> tuple[str | None, str | None, int]:
        """Return (eco, opening_name, book_end_ply) for deepest recognized position."""
        if not self._positions or not moves:
            return (None, None, 0)

        board = chess.Board()
        best_eco: str | None = None
        best_name: str | None = None
        book_end_ply = 0
        limit = min(len(moves), max_plies)

        for ply_idx in range(1, limit + 1):
            mv = moves[ply_idx - 1]
            if not board.is_legal(mv):
                break
            board.push(mv)
            hit = self._positions.get(board.epd())
            if hit is not None:
                best_eco, best_name = hit
                book_end_ply = ply_idx

        return (best_eco, best_name, book_end_ply)
