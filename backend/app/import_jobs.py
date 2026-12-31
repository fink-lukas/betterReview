"""Background bulk-import job coordinator (Chess.com & Lichess with hard date cutoff)."""

from __future__ import annotations

import asyncio
import io
import uuid
from datetime import datetime, timezone
from typing import Any

import chess.pgn
import httpx

from .analyzer import AnalysisCoordinator
from .db import get_conn, get_settings
from .importers import (
    iter_chesscom_games_since,
    iter_lichess_games_since,
    normalize_played_at,
)
from .opening_tree import index_game_transitions
from .openings import OpeningBook

BATCH_COMMIT_SIZE = 25


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _commit_import_batch(
    batch: list[dict[str, Any]],
    source: str,
    opening_book: OpeningBook,
) -> tuple[list[str], int]:
    """Insert a batch of games atomically + index opening_transitions & ECO."""
    new_ids: list[str] = []
    skipped = 0
    created_at = _utc_now()

    with get_conn() as conn:
        for data in batch:
            ext_id = data.get("external_id")
            if ext_id:
                existing = conn.execute(
                    "SELECT id FROM games WHERE source = ? AND external_id = ?",
                    (source, ext_id),
                ).fetchone()
                if existing:
                    skipped += 1
                    continue

            eco = data.get("eco")
            opening_name = data.get("opening_name")
            book_end_ply = int(data.get("book_end_ply") or 0)
            if (not eco or not opening_name) and data.get("pgn"):
                try:
                    g_obj = chess.pgn.read_game(io.StringIO(data["pgn"]))
                    if g_obj is not None:
                        m_eco, m_name, m_end = opening_book.match_game_opening(
                            list(g_obj.mainline_moves())
                        )
                        if not eco and m_eco:
                            eco = m_eco
                        if not opening_name and m_name:
                            opening_name = m_name
                        if not book_end_ply and m_end:
                            book_end_ply = m_end
                except Exception:
                    pass

            played_at = data.get("played_at") or normalize_played_at(
                data.get("date"), None, fallback_iso=created_at
            )
            game_id = str(uuid.uuid4())
            conn.execute(
                """
                INSERT INTO games (
                    id, source, external_id, pgn, white, black, white_elo, black_elo,
                    result, date, played_at, event, site, round, termination,
                    environment, time_control, time_class, eco, opening_name,
                    book_end_ply, total_plies, status, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'online', ?, ?, ?, ?, ?, ?, 'pending', ?)
                """,
                (
                    game_id,
                    source,
                    ext_id,
                    data["pgn"],
                    data.get("white") or "White",
                    data.get("black") or "Black",
                    data.get("white_elo"),
                    data.get("black_elo"),
                    data.get("result") or "*",
                    data.get("date") or "",
                    played_at,
                    data.get("event"),
                    data.get("site"),
                    data.get("round"),
                    data.get("termination"),
                    data.get("time_control") or "",
                    data.get("time_class") or "unknown",
                    eco,
                    opening_name,
                    book_end_ply,
                    data.get("total_plies") or 0,
                    created_at,
                ),
            )
            try:
                index_game_transitions(conn, game_id, data["pgn"])
            except Exception:
                pass
            new_ids.append(game_id)

    return new_ids, skipped


class ImportCoordinator:
    """Runs background bulk imports and emits live progress via AnalysisCoordinator's WS."""

    def __init__(
        self, opening_book: OpeningBook, analysis_coordinator: AnalysisCoordinator
    ) -> None:
        self.opening_book = opening_book
        self.analysis = analysis_coordinator
        self._jobs: dict[str, dict[str, Any]] = {}
        self._tasks: dict[str, asyncio.Task[None]] = {}
        self._cancelled: set[str] = set()

    def get_job(self, job_id: str) -> dict[str, Any] | None:
        return self._jobs.get(job_id)

    def get_all_jobs(self) -> list[dict[str, Any]]:
        return list(self._jobs.values())

    def _emit(self, job: dict[str, Any]) -> None:
        self.analysis._broadcast({"type": "import_progress", **job})

    def _prune_jobs(self, max_finished: int = 20) -> None:
        finished = [
            jid for jid, j in self._jobs.items() if j.get("status") != "running"
        ]
        if len(finished) > max_finished:
            for jid in finished[:-max_finished]:
                self._jobs.pop(jid, None)
                self._tasks.pop(jid, None)

    def cancel(self, job_id: str) -> bool:
        if job_id not in self._jobs:
            return False
        self._cancelled.add(job_id)
        job = self._jobs[job_id]
        if job["status"] == "running":
            job["status"] = "cancelled"
            job["current_label"] = "Cancelled"
            self._emit(dict(job))
        task = self._tasks.get(job_id)
        if task and not task.done():
            task.cancel()
        return True

    async def stop(self) -> None:
        for task in list(self._tasks.values()):
            if not task.done():
                task.cancel()
        for task in list(self._tasks.values()):
            try:
                await task
            except (asyncio.CancelledError, Exception):
                pass
        self._tasks.clear()

    def start_bulk_import(
        self,
        *,
        source: str,
        username: str,
        since_date: str | None = None,
        until_date: str | None = None,
        time_classes: list[str] | None = None,
        rated_filter: str = "all",
        min_moves: int = 0,
        color: str = "both",
        auto_analyze_limit: int = 0,
        preset: str | None = None,
        client: httpx.AsyncClient | None = None,
    ) -> str:
        job_id = str(uuid.uuid4())
        job: dict[str, Any] = {
            "job_id": job_id,
            "source": source,
            "username": username.strip(),
            "since_date": since_date or "",
            "until_date": until_date or "",
            "status": "running",
            "fetched": 0,
            "imported": 0,
            "skipped_duplicates": 0,
            "filtered_out": 0,
            "current_label": f"Connecting to {source}...",
            "error": None,
            "created_at": _utc_now(),
        }
        self._jobs[job_id] = job
        self._emit(dict(job))

        task = asyncio.create_task(
            self._run_job(
                job_id,
                source=source,
                username=username,
                since_date=since_date,
                until_date=until_date,
                time_classes=time_classes,
                rated_filter=rated_filter,
                min_moves=max(0, int(min_moves)),
                color=color,
                auto_analyze_limit=max(0, int(auto_analyze_limit)),
                preset=preset,
                client=client,
            )
        )
        self._tasks[job_id] = task
        return job_id

    async def _run_job(
        self,
        job_id: str,
        *,
        source: str,
        username: str,
        since_date: str | None,
        until_date: str | None,
        time_classes: list[str] | None,
        rated_filter: str,
        min_moves: int,
        color: str,
        auto_analyze_limit: int,
        preset: str | None,
        client: httpx.AsyncClient | None,
    ) -> None:
        job = self._jobs[job_id]
        batch: list[dict[str, Any]] = []
        newest_imported_ids: list[str] = []

        async def flush_batch() -> None:
            nonlocal batch
            if not batch:
                return
            to_save = batch
            batch = []
            new_ids, skipped = await asyncio.to_thread(
                _commit_import_batch, to_save, source, self.opening_book
            )
            job["imported"] += len(new_ids)
            job["skipped_duplicates"] += skipped
            if auto_analyze_limit > 0 and len(newest_imported_ids) < auto_analyze_limit:
                need = auto_analyze_limit - len(newest_imported_ids)
                newest_imported_ids.extend(new_ids[:need])
            self._emit(dict(job))

        try:
            settings = get_settings()
            if source == "chesscom":
                gen = iter_chesscom_games_since(
                    username,
                    since_date,
                    until_date=until_date,
                    time_classes=time_classes,
                    rated_filter=rated_filter,
                    min_moves=min_moves,
                    color=color,
                    stats_out=job,
                    client=client,
                )
            elif source == "lichess":
                gen = iter_lichess_games_since(
                    username,
                    since_date,
                    until_date=until_date,
                    time_classes=time_classes,
                    rated_filter=rated_filter,
                    min_moves=min_moves,
                    color=color,
                    stats_out=job,
                    token=str(settings.get("lichess_token") or ""),
                    client=client,
                )
            else:
                raise ValueError(f"Unsupported bulk import source: {source}")

            async for item in gen:
                if job_id in self._cancelled:
                    break
                job["fetched"] += 1
                job["current_label"] = f"{item.get('date') or ''} · {item.get('white')} vs {item.get('black')}"
                batch.append(item)
                if len(batch) >= BATCH_COMMIT_SIZE:
                    await flush_batch()
                elif job["fetched"] % 5 == 0:
                    self._emit(dict(job))

            if job_id not in self._cancelled:
                await flush_batch()
                if newest_imported_ids:
                    for gid in newest_imported_ids:
                        await self.analysis.enqueue(gid, preset=preset)
                job["status"] = "completed"
                job["current_label"] = f"Done — {job['imported']} imported, {job['skipped_duplicates']} skipped"
            else:
                await flush_batch()
                job["status"] = "cancelled"
                job["current_label"] = "Cancelled"
            self._emit(dict(job))
        except asyncio.CancelledError:
            job["status"] = "cancelled"
            job["current_label"] = "Cancelled"
            self._emit(dict(job))
        except Exception as exc:
            job["status"] = "failed"
            job["error"] = str(exc)
            job["current_label"] = f"Failed: {exc}"
            self._emit(dict(job))
        finally:
            self._cancelled.discard(job_id)
            self._prune_jobs()
