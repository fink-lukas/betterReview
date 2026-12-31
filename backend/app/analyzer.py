"""Async batch game analysis queue, Stockfish runner, and WebSocket broadcaster."""

from __future__ import annotations

import asyncio
import io
import json
import time
from datetime import datetime, timezone
from typing import Any

import chess
import chess.pgn

from .classifier import classify_move
from .config import ANALYSIS_PRESETS, resolve_analysis_preset
from .db import get_conn, get_settings
from .endgames import classify_endgame
from .engine import EngineManager
from .importers import parse_clock_seconds, parse_time_control
from .metrics import aggregate_accuracy, capped_cp_loss, move_accuracy, mover_win_pct
from .openings import OpeningBook
from .phases import detect_phases, ply_phase
from .rating import estimate_game_fide_rating

CLASSIFICATION_KEYS = (
    "book",
    "brilliant",
    "great",
    "best",
    "excellent",
    "good",
    "inaccuracy",
    "miss",
    "mistake",
    "blunder",
)


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _summarize_side(
    side_plies: list[dict[str, Any]],
) -> dict[str, Any]:
    counts = {k: 0 for k in CLASSIFICATION_KEYS}
    for p in side_plies:
        cls = p["classification"]
        if cls in counts:
            counts[cls] += 1

    non_book = [p for p in side_plies if p["classification"] != "book"]
    all_acc = [p["accuracy"] for p in non_book if p["accuracy"] is not None]
    all_wb = [p["win_before"] for p in non_book if p["win_before"] is not None]
    # Fallback to all plies if every move was book theory
    if not all_acc and side_plies:
        all_acc = [p["accuracy"] for p in side_plies if p["accuracy"] is not None]
        all_wb = [p["win_before"] for p in side_plies if p["win_before"] is not None]

    overall_acc = aggregate_accuracy(all_acc, all_wb)
    cp_losses = [p["cp_loss"] for p in non_book if p["cp_loss"] is not None]
    acpl = round(sum(cp_losses) / len(cp_losses), 1) if cp_losses else None

    phases: dict[str, dict[str, Any]] = {}
    for ph in ("opening", "middlegame", "endgame"):
        ph_plies = [p for p in side_plies if p["phase"] == ph]
        ph_acc = aggregate_accuracy(
            [p["accuracy"] for p in ph_plies if p["accuracy"] is not None],
            [p["win_before"] for p in ph_plies if p["win_before"] is not None],
        )
        ph_cp = [p["cp_loss"] for p in ph_plies if p["cp_loss"] is not None]
        phases[ph] = {
            "accuracy": ph_acc,
            "acpl": round(sum(ph_cp) / len(ph_cp), 1) if ph_cp else None,
            "moves": len(ph_plies),
        }

    avg_complexity = (
        round(sum(p["pv_gap_win_pct"] for p in non_book) / len(non_book), 2)
        if non_book
        else 0.0
    )
    blunder_rate = (counts["blunder"] / len(non_book)) if non_book else 0.0
    est_fide = estimate_game_fide_rating(
        accuracy=overall_acc,
        acpl=acpl,
        blunder_rate=blunder_rate,
        avg_complexity=avg_complexity,
        non_book_moves=len(non_book),
    )

    think_times = [
        p["time_spent_seconds"]
        for p in side_plies
        if p["time_spent_seconds"] is not None and p["time_spent_seconds"] >= 0
    ]
    avg_think = round(sum(think_times) / len(think_times), 1) if think_times else None

    return {
        "accuracy": overall_acc,
        "acpl": acpl,
        "est_fide": est_fide,
        "moves": len(side_plies),
        "non_book_moves": len(non_book),
        "avg_complexity": avg_complexity,
        "avg_think_seconds": avg_think,
        "counts": counts,
        "phases": phases,
    }


class AnalysisCoordinator:
    """Queues game analyses and streams live progress to WebSocket listeners."""

    def __init__(self, engine_manager: EngineManager, opening_book: OpeningBook) -> None:
        self.engine = engine_manager
        self.openings = opening_book
        self._queue: asyncio.Queue[tuple[str, str | None, int | None]] = asyncio.Queue()
        self._worker_task: asyncio.Task[None] | None = None
        self._cancelled: set[str] = set()
        self._queued: set[str] = set()
        self._progress: dict[str, dict[str, Any]] = {}
        self._subscribers: set[asyncio.Queue[dict[str, Any]]] = set()

    def start(self) -> None:
        loop = asyncio.get_running_loop()
        if getattr(self, "_loop", None) is not loop:
            self._queue = asyncio.Queue()
            self._queued.clear()
            self._loop = loop
        if self._worker_task is None or self._worker_task.done():
            self._worker_task = asyncio.create_task(self._worker_loop())

    async def stop(self) -> None:
        if self._worker_task and not self._worker_task.done():
            self._worker_task.cancel()
            try:
                await self._worker_task
            except asyncio.CancelledError:
                pass
        self._worker_task = None

    def subscribe(self) -> asyncio.Queue[dict[str, Any]]:
        q: asyncio.Queue[dict[str, Any]] = asyncio.Queue(maxsize=100)
        self._subscribers.add(q)
        return q

    def unsubscribe(self, q: asyncio.Queue[dict[str, Any]]) -> None:
        self._subscribers.discard(q)

    def get_progress(self, game_id: str) -> dict[str, Any] | None:
        return self._progress.get(game_id)

    def get_all_progress(self) -> dict[str, dict[str, Any]]:
        return dict(self._progress)

    def _broadcast(self, event: dict[str, Any]) -> None:
        for q in list(self._subscribers):
            if q.full():
                try:
                    q.get_nowait()
                except asyncio.QueueEmpty:
                    pass
            try:
                q.put_nowait(event)
            except asyncio.QueueFull:
                pass

    async def enqueue(
        self, game_id: str, preset: str | None = None, custom_depth: int | None = None
    ) -> None:
        self.start()
        self._cancelled.discard(game_id)
        if game_id in self._queued:
            return
        self._queued.add(game_id)
        with get_conn() as conn:
            conn.execute(
                "UPDATE games SET status = 'pending', error_message = NULL WHERE id = ?",
                (game_id,),
            )
        prog = {
            "game_id": game_id,
            "status": "pending",
            "current_ply": 0,
            "total_plies": 0,
            "depth": 0,
            "nps": 0,
            "eta_seconds": None,
        }
        self._progress[game_id] = prog
        self._broadcast(prog)
        await self._queue.put((game_id, preset, custom_depth))

    def cancel(self, game_id: str) -> None:
        self._cancelled.add(game_id)
        self._queued.discard(game_id)
        if game_id in self._progress:
            self._progress[game_id]["status"] = "cancelled"
            self._broadcast(dict(self._progress[game_id]))
            self._prune_progress()

    def remove_game(self, game_id: str) -> None:
        """Cancel and drop all in-memory tracking for a deleted game."""
        self._cancelled.add(game_id)
        self._queued.discard(game_id)
        self._progress.pop(game_id, None)

    def _prune_progress(self, max_finished: int = 50) -> None:
        active_statuses = {"pending", "analyzing"}
        finished_keys = [
            gid for gid, info in self._progress.items() if info.get("status") not in active_statuses
        ]
        if len(finished_keys) > max_finished:
            for gid in finished_keys[:-max_finished]:
                self._progress.pop(gid, None)

    async def _worker_loop(self) -> None:
        while True:
            game_id, preset, custom_depth = await self._queue.get()
            self._queued.discard(game_id)
            if game_id in self._cancelled:
                self._cancelled.discard(game_id)
                self._queue.task_done()
                continue
            try:
                await self._analyze_game(game_id, preset, custom_depth)
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                err = str(exc)
                with get_conn() as conn:
                    exists = conn.execute("SELECT 1 FROM games WHERE id = ?", (game_id,)).fetchone()
                    if not exists:
                        self._progress.pop(game_id, None)
                        self._cancelled.discard(game_id)
                        continue
                    conn.execute(
                        "UPDATE games SET status = 'failed', error_message = ? WHERE id = ?",
                        (err, game_id),
                    )
                event = {
                    "game_id": game_id,
                    "status": "failed",
                    "error": err,
                }
                self._progress[game_id] = event
                self._broadcast(event)
                self._prune_progress()
            finally:
                self._queue.task_done()

    async def _analyze_game(
        self, game_id: str, preset_name: str | None, custom_depth: int | None
    ) -> None:
        with get_conn() as conn:
            row = conn.execute("SELECT * FROM games WHERE id = ?", (game_id,)).fetchone()
        if row is None:
            return

        settings = get_settings()
        requested_preset_key = preset_name or settings.get("preset") or "balanced"
        row_keys = row.keys()
        chosen_preset_key = resolve_analysis_preset(
            requested_preset_key,
            time_class=row["time_class"] if "time_class" in row_keys else None,
            environment=row["environment"] if "environment" in row_keys else None,
        )
        preset = ANALYSIS_PRESETS.get(chosen_preset_key, ANALYSIS_PRESETS["balanced"])
        target_depth = int(custom_depth or preset["depth"])
        time_limit = max(0.08, preset["movetime_ms"] / 1000.0)
        if custom_depth and custom_depth > preset["depth"]:
            time_limit = max(time_limit, 1.8)
        multipv = int(preset["multipv"])

        game = chess.pgn.read_game(io.StringIO(row["pgn"]))
        if game is None:
            raise ValueError("Could not parse game PGN.")

        nodes = list(game.mainline())
        moves = [n.move for n in nodes]
        if not moves:
            raise ValueError("Game contains no moves.")

        boards: list[chess.Board] = [game.board()]
        clocks: list[float | None] = [None]
        for node in nodes:
            b = boards[-1].copy(stack=False)
            b.push(node.move)
            boards.append(b)
            clocks.append(parse_clock_seconds(node.comment))

        _, increment = parse_time_control(row["time_control"])
        eco, opening_name, book_end_ply = self.openings.match_game_opening(moves)
        if not eco and row["eco"]:
            eco = row["eco"]
        if not opening_name and row["opening_name"]:
            opening_name = row["opening_name"]
        mg_start, eg_start = detect_phases(boards, book_end_ply)
        endgame_type = classify_endgame(boards[eg_start]) if eg_start is not None else None
        total_plies = len(moves)

        with get_conn() as conn:
            conn.execute(
                "UPDATE games SET status = 'analyzing', error_message = NULL, "
                "total_plies = ?, eco = ?, opening_name = ?, "
                "book_end_ply = ?, middlegame_start_ply = ?, endgame_start_ply = ?, "
                "endgame_type = ? "
                "WHERE id = ?",
                (total_plies, eco, opening_name, book_end_ply, mg_start, eg_start, endgame_type, game_id),
            )

        game_token = object()
        t_start = time.monotonic()
        evals: list[dict[str, Any]] = []

        for ply in range(total_plies + 1):
            if game_id in self._cancelled:
                self._cancelled.discard(game_id)
                with get_conn() as conn:
                    conn.execute(
                        "UPDATE games SET status = 'pending' WHERE id = ?", (game_id,)
                    )
                return

            res = await self.engine.analyze_position(
                boards[ply],
                depth=target_depth,
                time_limit=time_limit,
                multipv=multipv,
                game_token=game_token,
            )
            if game_id in self._cancelled:
                self._cancelled.discard(game_id)
                self._progress.pop(game_id, None)
                with get_conn() as conn:
                    conn.execute(
                        "UPDATE games SET status = 'pending' WHERE id = ?", (game_id,)
                    )
                return
            evals.append(res)

            elapsed = time.monotonic() - t_start
            avg_per_ply = elapsed / (ply + 1)
            remaining = max(0.0, avg_per_ply * (total_plies - ply))
            prog = {
                "game_id": game_id,
                "status": "analyzing",
                "current_ply": ply,
                "total_plies": total_plies,
                "depth": res["depth"],
                "nps": res["nps"],
                "eta_seconds": round(remaining, 1),
            }
            self._progress[game_id] = prog
            self._broadcast(prog)

        # Build enriched ply records
        ply_records: list[dict[str, Any]] = []
        ply_records.append(
            {
                "game_id": game_id,
                "ply": 0,
                "move_number": 0,
                "side": None,
                "uci": None,
                "san": None,
                "fen": boards[0].fen(),
                "eval_cp": evals[0]["eval_cp"],
                "mate_in": evals[0]["mate_in"],
                "win_pct_white": evals[0]["win_pct_white"],
                "best_move_uci": evals[0]["best_move_uci"],
                "best_move_san": evals[0]["best_move_san"],
                "best_eval_cp": evals[0]["eval_cp"],
                "best_mate_in": evals[0]["mate_in"],
                "pv_json": json.dumps(evals[0]["pv_lines"]),
                "pv_gap_win_pct": evals[0]["pv_gap_win_pct"],
                "win_drop": 0.0,
                "cp_loss": 0.0,
                "accuracy": None,
                "phase": "opening",
                "classification": None,
                "comment": "",
                "is_key_moment": 0,
                "clock_seconds": None,
                "time_spent_seconds": None,
                "depth": evals[0]["depth"],
            }
        )

        last_clock: dict[str, float | None] = {"white": None, "black": None}
        for ply in range(1, total_plies + 1):
            board_before = boards[ply - 1]
            move = moves[ply - 1]
            san = board_before.san(move)
            side = "white" if board_before.turn == chess.WHITE else "black"
            move_num = board_before.fullmove_number

            before_ev = evals[ply - 1]
            after_ev = evals[ply]
            win_before = mover_win_pct(before_ev["win_pct_white"], side)
            win_after = mover_win_pct(after_ev["win_pct_white"], side)
            win_drop = max(0.0, win_before - win_after)
            cp_loss = capped_cp_loss(
                before_ev["eval_cp"],
                before_ev["mate_in"],
                after_ev["eval_cp"],
                after_ev["mate_in"],
                side,
            )
            acc = move_accuracy(win_before, win_after)
            phase = ply_phase(ply, mg_start, eg_start)

            clk = clocks[ply]
            spent: float | None = None
            prev_clk = last_clock[side]
            if clk is not None and prev_clk is not None:
                raw_spent = prev_clk + increment - clk
                spent = round(max(0.0, raw_spent), 1)
            if clk is not None:
                last_clock[side] = clk

            # Detect turning point (sign flip in white advantage)
            is_turning = (
                (before_ev["win_pct_white"] >= 55.0 and after_ev["win_pct_white"] <= 45.0)
                or (before_ev["win_pct_white"] <= 45.0 and after_ev["win_pct_white"] >= 55.0)
            )
            pv_after_uci = (
                after_ev["pv_lines"][0]["uci_line"] if after_ev["pv_lines"] else []
            )
            classification, is_key, comment = classify_move(
                ply=ply,
                side=side,
                board_before=board_before,
                move=move,
                san=san,
                best_move_uci=before_ev["best_move_uci"],
                best_move_san=before_ev["best_move_san"],
                win_before=win_before,
                win_after=win_after,
                cp_loss=cp_loss,
                pv_gap_win_pct=before_ev["pv_gap_win_pct"],
                book_end_ply=book_end_ply,
                opening_name=opening_name,
                mate_before_white=before_ev["mate_in"],
                mate_after_white=after_ev["mate_in"],
                pv_after_uci=pv_after_uci,
                clock_seconds=clk,
                is_turning_point=is_turning,
            )

            ply_records.append(
                {
                    "game_id": game_id,
                    "ply": ply,
                    "move_number": move_num,
                    "side": side,
                    "uci": move.uci(),
                    "san": san,
                    "fen": boards[ply].fen(),
                    "eval_cp": after_ev["eval_cp"],
                    "mate_in": after_ev["mate_in"],
                    "win_pct_white": after_ev["win_pct_white"],
                    "best_move_uci": before_ev["best_move_uci"],
                    "best_move_san": before_ev["best_move_san"],
                    "best_eval_cp": before_ev["eval_cp"],
                    "best_mate_in": before_ev["mate_in"],
                    "pv_json": json.dumps(after_ev["pv_lines"]),
                    "pv_gap_win_pct": before_ev["pv_gap_win_pct"],
                    "win_drop": round(win_drop, 2),
                    "cp_loss": cp_loss,
                    "accuracy": round(acc, 1),
                    "phase": phase,
                    "classification": classification,
                    "comment": comment,
                    "is_key_moment": 1 if is_key else 0,
                    "clock_seconds": clk,
                    "time_spent_seconds": spent,
                    "depth": after_ev["depth"],
                    # transient helper for summary aggregation
                    "win_before": win_before,
                }
            )

        white_plies = [p for p in ply_records[1:] if p["side"] == "white"]
        black_plies = [p for p in ply_records[1:] if p["side"] == "black"]
        white_summary = _summarize_side(white_plies)
        black_summary = _summarize_side(black_plies)
        key_moments = [p["ply"] for p in ply_records[1:] if p["is_key_moment"]]
        summary = {
            "white": white_summary,
            "black": black_summary,
            "key_moments": key_moments,
            "duration_seconds": round(time.monotonic() - t_start, 2),
            "target_depth": target_depth,
            "preset": chosen_preset_key,
            "requested_preset": requested_preset_key,
            "book_end_ply": book_end_ply,
            "middlegame_start_ply": mg_start,
            "endgame_start_ply": eg_start,
        }

        analyzed_at = _utc_now()
        with get_conn() as conn:
            still_exists = conn.execute(
                "SELECT 1 FROM games WHERE id = ?", (game_id,)
            ).fetchone()
            if still_exists is None or game_id in self._cancelled:
                self._cancelled.discard(game_id)
                self._progress.pop(game_id, None)
                return
            conn.execute("DELETE FROM plies WHERE game_id = ?", (game_id,))
            conn.executemany(
                """
                INSERT INTO plies (
                    game_id, ply, move_number, side, uci, san, fen,
                    eval_cp, mate_in, win_pct_white,
                    best_move_uci, best_move_san, best_eval_cp, best_mate_in,
                    pv_json, pv_gap_win_pct, win_drop, cp_loss, accuracy,
                    phase, classification, comment, is_key_moment,
                    clock_seconds, time_spent_seconds, depth
                ) VALUES (
                    :game_id, :ply, :move_number, :side, :uci, :san, :fen,
                    :eval_cp, :mate_in, :win_pct_white,
                    :best_move_uci, :best_move_san, :best_eval_cp, :best_mate_in,
                    :pv_json, :pv_gap_win_pct, :win_drop, :cp_loss, :accuracy,
                    :phase, :classification, :comment, :is_key_moment,
                    :clock_seconds, :time_spent_seconds, :depth
                )
                """,
                ply_records,
            )
            conn.execute(
                """
                UPDATE games SET
                    status = 'completed',
                    error_message = NULL,
                    analysis_depth = ?,
                    engine_name = ?,
                    analyzed_at = ?,
                    white_accuracy = ?,
                    black_accuracy = ?,
                    white_acpl = ?,
                    black_acpl = ?,
                    white_est_fide = ?,
                    black_est_fide = ?,
                    white_blunders = ?,
                    black_blunders = ?,
                    white_mistakes = ?,
                    black_mistakes = ?,
                    white_brilliants = ?,
                    black_brilliants = ?,
                    summary_json = ?
                WHERE id = ?
                """,
                (
                    target_depth,
                    self.engine.engine_name,
                    analyzed_at,
                    white_summary["accuracy"],
                    black_summary["accuracy"],
                    white_summary["acpl"],
                    black_summary["acpl"],
                    white_summary["est_fide"],
                    black_summary["est_fide"],
                    int(white_summary["counts"].get("blunder", 0)),
                    int(black_summary["counts"].get("blunder", 0)),
                    int(white_summary["counts"].get("mistake", 0)),
                    int(black_summary["counts"].get("mistake", 0)),
                    int(white_summary["counts"].get("brilliant", 0)),
                    int(black_summary["counts"].get("brilliant", 0)),
                    json.dumps(summary),
                    game_id,
                ),
            )

        done_event = {
            "game_id": game_id,
            "status": "completed",
            "current_ply": total_plies,
            "total_plies": total_plies,
            "depth": target_depth,
            "nps": evals[-1]["nps"] if evals else 0,
            "eta_seconds": 0.0,
        }
        self._progress[game_id] = done_event
        self._broadcast(done_event)
        self._prune_progress()
