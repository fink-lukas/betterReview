"""Async UCI engine manager for Stockfish 19 (batch analyzer + live explorer)."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import chess
import chess.engine

from .config import DEFAULT_ENGINE_PATH
from .metrics import score_to_win_pct


def _validate_board(fen: str) -> chess.Board:
    board = chess.Board(fen)
    if not board.is_valid():
        raise ValueError("Invalid chess position (illegal board state).")
    return board


def _parse_white_score(score: chess.engine.PovScore | None) -> tuple[int | None, int | None, float]:
    """Return (eval_cp_white, mate_in_white, win_pct_white)."""
    if score is None:
        return (0, None, 50.0)
    white = score.white()
    mate = white.mate()
    if mate is not None:
        cp_proxy = 10000 if mate > 0 else -10000
        return (cp_proxy, int(mate), score_to_win_pct(cp_proxy, int(mate)))
    cp = white.score(mate_score=10000)
    if cp is None:
        return (0, None, 50.0)
    return (int(cp), None, score_to_win_pct(int(cp), None))


def _pv_to_dict(board: chess.Board, info: chess.engine.InfoDict) -> dict[str, Any]:
    cp, mate, win_pct = _parse_white_score(info.get("score"))
    pv_moves: list[chess.Move] = list(info.get("pv") or [])
    uci_line: list[str] = []
    san_line: list[str] = []
    sim = board.copy(stack=False)
    for mv in pv_moves[:10]:
        if mv not in sim.legal_moves:
            break
        uci_line.append(mv.uci())
        san_line.append(sim.san(mv))
        sim.push(mv)
    return {
        "uci_line": uci_line,
        "san_line": san_line,
        "eval_cp": cp,
        "mate_in": mate,
        "win_pct_white": round(win_pct, 2),
        "depth": int(info.get("depth") or 0),
    }


class EngineManager:
    """Manages a dedicated batch analyzer engine and a responsive live explorer engine."""

    def __init__(self, engine_path: str | None = None, threads: int = 12, hash_mb: int = 1024) -> None:
        self.engine_path = Path(engine_path) if engine_path else DEFAULT_ENGINE_PATH
        self.threads = max(1, int(threads))
        self.hash_mb = max(16, int(hash_mb))

        self._analyzer_transport: asyncio.SubprocessTransport | None = None
        self._analyzer_engine: chess.engine.UciProtocol | None = None
        self._analyzer_lock = asyncio.Lock()

        self._explorer_transport: asyncio.SubprocessTransport | None = None
        self._explorer_engine: chess.engine.UciProtocol | None = None
        self._explorer_lock = asyncio.Lock()
        self._preempt_waiters: int = 0

        self.engine_name: str = "Not started"
        self.status: str = "stopped"

    async def _spawn_engine(
        self, path: Path, threads: int, hash_mb: int
    ) -> tuple[asyncio.SubprocessTransport, chess.engine.UciProtocol]:
        if not path.exists():
            raise FileNotFoundError(f"Engine binary not found at {path}")
        transport, engine = await chess.engine.popen_uci(str(path))
        options: dict[str, Any] = {}
        if "Threads" in engine.options:
            opt = engine.options["Threads"]
            options["Threads"] = max(int(opt.min or 1), min(int(opt.max or 128), threads))
        if "Hash" in engine.options:
            opt = engine.options["Hash"]
            options["Hash"] = max(int(opt.min or 1), min(int(opt.max or 32768), hash_mb))
        if options:
            await engine.configure(options)
        return transport, engine  # type: ignore[return-value]

    @staticmethod
    def _is_alive(
        engine: chess.engine.UciProtocol | None,
        transport: asyncio.SubprocessTransport | None,
    ) -> bool:
        if engine is None:
            return False
        if transport is not None and transport.is_closing():
            return False
        rc = getattr(engine, "returncode", None)
        if rc is not None and hasattr(rc, "done") and rc.done():
            return False
        return True

    async def ensure_analyzer(self) -> chess.engine.UciProtocol:
        async with self._analyzer_lock:
            if self._is_alive(self._analyzer_engine, self._analyzer_transport):
                return self._analyzer_engine  # type: ignore[return-value]
            transport, engine = await self._spawn_engine(
                self.engine_path, self.threads, self.hash_mb
            )
            self._analyzer_transport = transport
            self._analyzer_engine = engine
            self.engine_name = engine.id.get("name", "UCI Engine")
            self.status = "ready"
            return engine

    async def _reset_explorer_unlocked(self) -> None:
        """Force-close and clear the explorer engine. Caller must hold `_explorer_lock`."""
        engine = self._explorer_engine
        transport = self._explorer_transport
        self._explorer_engine = None
        self._explorer_transport = None
        if engine is not None:
            try:
                await asyncio.wait_for(engine.quit(), timeout=1.5)
            except Exception:
                pass
        if transport is not None:
            try:
                transport.close()
            except Exception:
                pass

    async def _ensure_explorer_unlocked(self) -> chess.engine.UciProtocol:
        """Return a live explorer engine. Caller must hold `_explorer_lock`."""
        if self._is_alive(self._explorer_engine, self._explorer_transport):
            return self._explorer_engine  # type: ignore[return-value]
        exp_threads = max(1, min(6, self.threads))
        exp_hash = max(64, min(256, self.hash_mb))
        transport, engine = await self._spawn_engine(
            self.engine_path, exp_threads, exp_hash
        )
        self._explorer_transport = transport
        self._explorer_engine = engine
        if self.engine_name == "Not started":
            self.engine_name = engine.id.get("name", "UCI Engine")
        self.status = "ready"
        return engine

    async def ensure_explorer(self) -> chess.engine.UciProtocol:
        async with self._explorer_lock:
            return await self._ensure_explorer_unlocked()

    async def configure(
        self, *, engine_path: str | None = None, threads: int | None = None, hash_mb: int | None = None
    ) -> dict[str, Any]:
        path_changed = engine_path is not None and Path(engine_path) != self.engine_path
        if engine_path is not None:
            self.engine_path = Path(engine_path)
        if threads is not None:
            self.threads = max(1, int(threads))
        if hash_mb is not None:
            self.hash_mb = max(16, int(hash_mb))

        if path_changed:
            await self.shutdown()
            await self.ensure_analyzer()
        else:
            if self._is_alive(self._analyzer_engine, self._analyzer_transport):
                async with self._analyzer_lock:
                    opts: dict[str, Any] = {}
                    if "Threads" in self._analyzer_engine.options:  # type: ignore[union-attr]
                        opts["Threads"] = self.threads
                    if "Hash" in self._analyzer_engine.options:  # type: ignore[union-attr]
                        opts["Hash"] = self.hash_mb
                    if opts:
                        await self._analyzer_engine.configure(opts)  # type: ignore[union-attr]
            if self._is_alive(self._explorer_engine, self._explorer_transport):
                async with self._explorer_lock:
                    opts = {}
                    if "Threads" in self._explorer_engine.options:  # type: ignore[union-attr]
                        opts["Threads"] = max(1, min(6, self.threads))
                    if "Hash" in self._explorer_engine.options:  # type: ignore[union-attr]
                        opts["Hash"] = max(64, min(256, self.hash_mb))
                    if opts:
                        await self._explorer_engine.configure(opts)  # type: ignore[union-attr]

        return {
            "engine_path": str(self.engine_path),
            "engine_name": self.engine_name,
            "threads": self.threads,
            "hash_mb": self.hash_mb,
            "status": self.status,
        }

    async def analyze_position(
        self,
        board: chess.Board,
        *,
        depth: int = 20,
        time_limit: float = 2.0,
        multipv: int = 2,
        game_token: object | None = None,
    ) -> dict[str, Any]:
        """Analyze one position synchronously on the dedicated analyzer engine."""
        if board.is_game_over(claim_draw=False):
            if board.is_checkmate():
                mate_val = 0
                # Side to move is checkmated -> winner is opposite color
                win_pct = 0.0 if board.turn == chess.WHITE else 100.0
                cp_proxy = -10000 if board.turn == chess.WHITE else 10000
                return {
                    "eval_cp": cp_proxy,
                    "mate_in": mate_val,
                    "win_pct_white": win_pct,
                    "best_move_uci": None,
                    "best_move_san": None,
                    "pv_lines": [],
                    "pv_gap_win_pct": 0.0,
                    "depth": 0,
                    "nps": 0,
                }
            return {
                "eval_cp": 0,
                "mate_in": None,
                "win_pct_white": 50.0,
                "best_move_uci": None,
                "best_move_san": None,
                "pv_lines": [],
                "pv_gap_win_pct": 0.0,
                "depth": 0,
                "nps": 0,
            }

        engine = await self.ensure_analyzer()
        legal_count = board.legal_moves.count()
        actual_multipv = max(1, min(multipv, legal_count))
        limit = chess.engine.Limit(depth=depth, time=time_limit)

        async with self._analyzer_lock:
            raw_infos = await engine.analyse(
                board, limit, multipv=actual_multipv, game=game_token
            )

        infos = raw_infos if isinstance(raw_infos, list) else [raw_infos]
        infos.sort(key=lambda d: int(d.get("multipv") or 1))
        pv_lines = [_pv_to_dict(board, info) for info in infos]
        primary = pv_lines[0] if pv_lines else {
            "uci_line": [],
            "san_line": [],
            "eval_cp": 0,
            "mate_in": None,
            "win_pct_white": 50.0,
            "depth": 0,
        }
        best_uci = primary["uci_line"][0] if primary["uci_line"] else None
        best_san = primary["san_line"][0] if primary["san_line"] else None

        # PV gap from the side-to-move's POV
        pv_gap = 0.0
        if len(pv_lines) >= 2:
            w1 = pv_lines[0]["win_pct_white"]
            w2 = pv_lines[1]["win_pct_white"]
            if board.turn == chess.WHITE:
                pv_gap = max(0.0, w1 - w2)
            else:
                pv_gap = max(0.0, (100.0 - w1) - (100.0 - w2))

        nps = int(infos[0].get("nps") or 0) if infos else 0
        reached_depth = int(infos[0].get("depth") or 0) if infos else 0
        return {
            "eval_cp": primary["eval_cp"],
            "mate_in": primary["mate_in"],
            "win_pct_white": primary["win_pct_white"],
            "best_move_uci": best_uci,
            "best_move_san": best_san,
            "pv_lines": pv_lines,
            "pv_gap_win_pct": round(pv_gap, 2),
            "depth": reached_depth,
            "nps": nps,
        }

    async def best_move_reply(
        self, board: chess.Board, *, depth: int = 14, time_limit: float = 0.7
    ) -> chess.engine.InfoDict:
        """Compute a single opponent reply on the explorer engine with timeout & auto-recovery."""
        self._preempt_waiters += 1
        try:
            async with self._explorer_lock:
                last_exc: Exception | None = None
                for attempt in range(2):
                    try:
                        engine = await self._ensure_explorer_unlocked()
                        return await asyncio.wait_for(
                            engine.analyse(
                                board, chess.engine.Limit(depth=depth, time=time_limit)
                            ),
                            timeout=max(5.0, time_limit + 6.0),
                        )
                    except (asyncio.TimeoutError, chess.engine.EngineError, asyncio.InvalidStateError) as exc:
                        last_exc = exc
                        await self._reset_explorer_unlocked()
                        if attempt == 1:
                            raise
                raise RuntimeError(f"Explorer engine failed: {last_exc}")
        finally:
            self._preempt_waiters = max(0, self._preempt_waiters - 1)

    async def evaluate_single_move(
        self, fen: str, uci_move: str, depth: int = 16
    ) -> dict[str, Any]:
        """Evaluate a candidate move on `fen` for Retry Mistake & Study modes."""
        board = _validate_board(fen)
        move = chess.Move.from_uci(uci_move)
        if move not in board.legal_moves:
            raise ValueError(f"Illegal move {uci_move} for position")
        san = board.san(move)

        limit_before = chess.engine.Limit(depth=depth, time=0.8)
        limit_after = chess.engine.Limit(depth=max(12, depth - 1), time=0.6)

        self._preempt_waiters += 1
        try:
            async with self._explorer_lock:
                for attempt in range(2):
                    try:
                        engine = await self._ensure_explorer_unlocked()
                        before_infos = await asyncio.wait_for(
                            engine.analyse(
                                board,
                                limit_before,
                                multipv=min(2, board.legal_moves.count()),
                            ),
                            timeout=8.0,
                        )
                        b_list = before_infos if isinstance(before_infos, list) else [before_infos]
                        b_list.sort(key=lambda d: int(d.get("multipv") or 1))
                        b_pv = _pv_to_dict(board, b_list[0])
                        best_uci = b_pv["uci_line"][0] if b_pv["uci_line"] else None
                        best_san = b_pv["san_line"][0] if b_pv["san_line"] else None

                        after = board.copy(stack=False)
                        after.push(move)
                        if after.is_checkmate():
                            a_cp = 10000 if board.turn == chess.WHITE else -10000
                            a_mate = 0
                            a_win_white = 100.0 if board.turn == chess.WHITE else 0.0
                        elif after.is_game_over(claim_draw=False):
                            a_cp, a_mate, a_win_white = 0, None, 50.0
                        else:
                            after_info = await asyncio.wait_for(
                                engine.analyse(after, limit_after),
                                timeout=8.0,
                            )
                            a_cp, a_mate, a_win_white = _parse_white_score(after_info.get("score"))
                        break
                    except (asyncio.TimeoutError, chess.engine.EngineError, asyncio.InvalidStateError):
                        await self._reset_explorer_unlocked()
                        if attempt == 1:
                            raise
        finally:
            self._preempt_waiters = max(0, self._preempt_waiters - 1)

        side = "white" if board.turn == chess.WHITE else "black"
        win_before = b_pv["win_pct_white"] if side == "white" else 100.0 - b_pv["win_pct_white"]
        win_after = a_win_white if side == "white" else 100.0 - a_win_white
        win_drop = max(0.0, win_before - win_after)

        if move.uci() == best_uci or win_drop <= 1.2:
            verdict = "best"
        elif win_drop <= 3.5:
            verdict = "excellent"
        elif win_drop <= 6.5:
            verdict = "good"
        else:
            verdict = "worse"

        return {
            "uci": uci_move,
            "san": san,
            "best_uci": best_uci,
            "best_san": best_san,
            "eval_cp": a_cp,
            "mate_in": a_mate,
            "win_pct_white": round(a_win_white, 2),
            "win_drop": round(win_drop, 2),
            "verdict": verdict,
        }

    async def stream_position(
        self, fen: str, *, multipv: int = 3, max_depth: int = 28
    ) -> AsyncIterator[dict[str, Any]]:
        """Stream live MultiPV Stockfish updates for the Explorer panel."""
        board = _validate_board(fen)
        if board.is_game_over(claim_draw=False):
            yield {
                "fen": fen,
                "depth": 0,
                "nps": 0,
                "nodes": 0,
                "lines": [],
                "game_over": True,
            }
            return

        actual_multipv = max(1, min(multipv, board.legal_moves.count()))
        limit = chess.engine.Limit(depth=max_depth, time=20.0)

        async with self._explorer_lock:
            engine = await self._ensure_explorer_unlocked()
            lines_by_idx: dict[int, dict[str, Any]] = {}
            last_depth = -1
            last_nps = 0
            last_nodes = 0
            try:
                analysis = await asyncio.wait_for(
                    engine.analysis(board, limit, multipv=actual_multipv),
                    timeout=5.0,
                )
            except BaseException:
                # Cancelling or timing out during `engine.analysis()` handshake can
                # leave python-chess's UciProtocol waiting on a cancelled future
                # (`InvalidStateError` in `_readyok`), wedging all future commands.
                # Reset the explorer subprocess so the next caller gets a clean engine.
                await self._reset_explorer_unlocked()
                raise

            try:
                with analysis:
                    async for info in analysis:
                        if self._preempt_waiters > 0:
                            break
                        mpv = int(info.get("multipv") or 1)
                        if "score" not in info or "pv" not in info:
                            continue
                        lines_by_idx[mpv] = _pv_to_dict(board, info)
                        cur_depth = int(info.get("depth") or 0)
                        last_nps = int(info.get("nps") or last_nps)
                        last_nodes = int(info.get("nodes") or last_nodes)
                        # Emit whenever we have a fresh complete depth snapshot or depth advances
                        if cur_depth >= last_depth and (
                            mpv == actual_multipv or len(lines_by_idx) == 1
                        ):
                            last_depth = cur_depth
                            ordered = [lines_by_idx[k] for k in sorted(lines_by_idx)]
                            yield {
                                "fen": fen,
                                "depth": cur_depth,
                                "nps": last_nps,
                                "nodes": last_nodes,
                                "lines": ordered,
                                "game_over": False,
                            }
            except (chess.engine.EngineError, asyncio.InvalidStateError):
                await self._reset_explorer_unlocked()
                raise

    async def shutdown(self) -> None:
        for attr_engine, attr_transport in (
            ("_analyzer_engine", "_analyzer_transport"),
            ("_explorer_engine", "_explorer_transport"),
        ):
            engine = getattr(self, attr_engine)
            if engine is not None:
                try:
                    await engine.quit()
                except Exception:
                    pass
                setattr(self, attr_engine, None)
            transport = getattr(self, attr_transport)
            if transport is not None:
                try:
                    transport.close()
                except Exception:
                    pass
                setattr(self, attr_transport, None)
        self.status = "stopped"
