"""Idempotent startup backfill for schema v2 metadata, counts, and opening transitions."""

from __future__ import annotations

import io
import json
import logging
from typing import Any

import chess.pgn

from .db import get_conn
from .endgames import classify_endgame
from .importers import detect_environment, normalize_played_at, parse_time_control
from .opening_tree import index_game_transitions
from .openings import OpeningBook

logger = logging.getLogger(__name__)


def _extract_counts_from_summary(summary_json: str | None) -> dict[str, int | None]:
    if not summary_json:
        return {
            "white_blunders": None,
            "black_blunders": None,
            "white_mistakes": None,
            "black_mistakes": None,
            "white_brilliants": None,
            "black_brilliants": None,
        }
    try:
        summary = json.loads(summary_json)
    except (TypeError, json.JSONDecodeError):
        return {
            "white_blunders": None,
            "black_blunders": None,
            "white_mistakes": None,
            "black_mistakes": None,
            "white_brilliants": None,
            "black_brilliants": None,
        }
    w_counts = (summary.get("white") or {}).get("counts") or {}
    b_counts = (summary.get("black") or {}).get("counts") or {}
    return {
        "white_blunders": int(w_counts.get("blunder", 0)),
        "black_blunders": int(b_counts.get("blunder", 0)),
        "white_mistakes": int(w_counts.get("mistake", 0)),
        "black_mistakes": int(b_counts.get("mistake", 0)),
        "white_brilliants": int(w_counts.get("brilliant", 0)),
        "black_brilliants": int(b_counts.get("brilliant", 0)),
    }


def backfill_game_metadata(opening_book: OpeningBook | None = None) -> int:
    """Backfill played_at, PGN metadata, environment, ECO, and cached counts."""
    updated = 0
    with get_conn() as conn:
        rows = conn.execute(
            """
            SELECT id, source, external_id, pgn, date, time_control, time_class,
                   eco, opening_name, book_end_ply, environment, played_at,
                   event, site, round, termination, created_at, summary_json,
                   white_blunders, endgame_start_ply, endgame_type
            FROM games
            WHERE played_at IS NULL
               OR (summary_json IS NOT NULL AND white_blunders IS NULL)
               OR (eco IS NULL AND pgn IS NOT NULL)
               OR (event IS NULL AND pgn IS NOT NULL)
               OR (endgame_start_ply IS NOT NULL AND endgame_type IS NULL)
            """
        ).fetchall()

        for row in rows:
            updates: dict[str, Any] = {}
            pgn_game = chess.pgn.read_game(io.StringIO(row["pgn"])) if row["pgn"] else None
            headers = pgn_game.headers if pgn_game else {}

            if row["played_at"] is None:
                date_str = headers.get("UTCDate") or headers.get("Date") or row["date"]
                time_str = headers.get("UTCTime") or headers.get("StartTime")
                updates["played_at"] = normalize_played_at(
                    date_str, time_str, fallback_iso=row["created_at"]
                )

            if row["event"] is None and headers.get("Event"):
                updates["event"] = headers.get("Event")
            if row["site"] is None and headers.get("Site"):
                updates["site"] = headers.get("Site")
            if row["round"] is None and headers.get("Round"):
                updates["round"] = headers.get("Round")
            if row["termination"] is None and headers.get("Termination"):
                updates["termination"] = headers.get("Termination")

            if row["source"] == "pgn" and row["environment"] == "online":
                detected = detect_environment(
                    row["source"],
                    headers.get("Site") or row["site"],
                    headers.get("Event") or row["event"],
                    headers.get("Link") or row["external_id"],
                )
                if detected != row["environment"]:
                    updates["environment"] = detected

            if row["time_control"] and row["time_class"] in ("unknown", "classical"):
                tc_class, _ = parse_time_control(row["time_control"])
                if tc_class != row["time_class"] and tc_class != "unknown":
                    updates["time_class"] = tc_class

            if opening_book is not None and pgn_game is not None and not row["eco"]:
                if not headers.get("FEN") and headers.get("SetUp") != "1":
                    try:
                        moves = list(pgn_game.mainline_moves())
                        eco, op_name, book_end = opening_book.match_game_opening(moves)
                        if eco:
                            updates["eco"] = eco
                        if op_name and not row["opening_name"]:
                            updates["opening_name"] = op_name
                        if book_end and not row["book_end_ply"]:
                            updates["book_end_ply"] = book_end
                    except Exception as exc:
                        logger.warning("Failed to match opening for %s: %s", row["id"], exc)

            if row["summary_json"] and row["white_blunders"] is None:
                counts = _extract_counts_from_summary(row["summary_json"])
                updates.update(counts)

            if row["endgame_start_ply"] is not None and not row["endgame_type"] and pgn_game is not None:
                try:
                    eg_ply = int(row["endgame_start_ply"])
                    b = pgn_game.board()
                    for idx, mv in enumerate(pgn_game.mainline_moves(), start=1):
                        b.push(mv)
                        if idx == eg_ply:
                            updates["endgame_type"] = classify_endgame(b)
                            break
                except Exception:
                    pass

            if updates:
                set_clause = ", ".join(f"{k} = ?" for k in updates)
                conn.execute(
                    f"UPDATE games SET {set_clause} WHERE id = ?",
                    [*updates.values(), row["id"]],
                )
                updated += 1
    return updated


def backfill_opening_transitions() -> int:
    """Populate opening_transitions for any games missing transition rows."""
    indexed_games = 0
    with get_conn() as conn:
        rows = conn.execute(
            """
            SELECT g.id, g.pgn
            FROM games g
            WHERE NOT EXISTS (
                SELECT 1 FROM opening_transitions ot WHERE ot.game_id = g.id
            )
            """
        ).fetchall()

        for row in rows:
            try:
                index_game_transitions(conn, row["id"], row["pgn"])
                indexed_games += 1
            except Exception as exc:
                logger.warning("Failed to index transitions for %s: %s", row["id"], exc)
    return indexed_games
