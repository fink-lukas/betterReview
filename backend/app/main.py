"""FastAPI application: REST API, WebSockets, Stockfish lifecycle, and SPA serving."""

from __future__ import annotations

import asyncio
import json
import uuid
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Query, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from .analyzer import AnalysisCoordinator
from .backfill import backfill_game_metadata, backfill_opening_transitions
from .config import FRONTEND_DIST_DIR, detect_hardware
from .db import get_conn, get_settings, init_db, update_settings
from .engine import EngineManager
from .importers import (
    SAMPLE_GAMES,
    detect_environment,
    fetch_chesscom_games,
    fetch_lichess_games,
    normalize_played_at,
    parse_pgn_text,
)
from .import_jobs import ImportCoordinator
from .insights import compute_insights
from .library import find_unanalyzed_filtered_ids, query_games_paginated
from .opening_tree import (
    fetch_lichess_masters,
    index_game_transitions,
    query_position,
    query_subtree,
)
from .openings import OpeningBook
from .studies import (
    evaluate_endgame_step,
    get_studies,
    record_study_review,
)

opening_book = OpeningBook(auto_load=False)
engine_manager = EngineManager()
coordinator = AnalysisCoordinator(engine_manager, opening_book)
import_coordinator = ImportCoordinator(opening_book, coordinator)


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    opening_book.load()
    settings = get_settings()
    engine_manager.engine_path = Path(settings["engine_path"])
    engine_manager.threads = int(settings["threads"])
    engine_manager.hash_mb = int(settings["hash_mb"])
    # Reset any games left stuck in 'analyzing' from a previous crash
    with get_conn() as conn:
        conn.execute(
            "UPDATE games SET status = 'pending' WHERE status = 'analyzing'"
        )
    # Run lightweight metadata backfill synchronously; transition indexing runs in background
    await asyncio.to_thread(backfill_game_metadata, opening_book)
    bg_backfill = asyncio.create_task(asyncio.to_thread(backfill_opening_transitions))
    coordinator.start()
    yield
    if not bg_backfill.done():
        bg_backfill.cancel()
        try:
            await bg_backfill
        except asyncio.CancelledError:
            pass
    await import_coordinator.stop()
    await coordinator.stop()
    await engine_manager.shutdown()


app = FastAPI(title="Chess Game Review Local", version="0.1.0", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://127.0.0.1:5173", "http://localhost:5173", "http://127.0.0.1:8765"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# ── Pydantic request schemas ─────────────────────────────────────────────────


class SettingsPatch(BaseModel):
    threads: int | None = Field(None, ge=1, le=128)
    hash_mb: int | None = Field(None, ge=16, le=16384)
    preset: str | None = None
    custom_depth: int | None = Field(None, ge=8, le=32)
    engine_path: str | None = None
    board_theme: str | None = None
    sound_enabled: bool | None = None
    my_usernames: list[str] | None = None
    lichess_token: str | None = None
    syzygy_path: str | None = None
    use_lichess_tablebase: bool | None = None
    use_lichess_explorer: bool | None = None


class ImportPgnRequest(BaseModel):
    pgn: str
    auto_analyze: bool = True
    preset: str | None = None
    environment: str | None = None  # None/'auto' | 'online' | 'otb'


class GamePatchRequest(BaseModel):
    environment: str | None = None
    is_starred: bool | None = None
    tags: list[str] | None = None
    notes: str | None = None
    event: str | None = None
    date: str | None = None


class ImportSampleRequest(BaseModel):
    auto_analyze: bool = True
    preset: str | None = None


class BulkImportRequest(BaseModel):
    source: str
    username: str
    since_date: str | None = None
    auto_analyze_limit: int = Field(0, ge=0, le=200)
    preset: str | None = None


class ImportBatchGame(BaseModel):
    source: str = "pgn"
    external_id: str | None = None
    pgn: str
    white: str | None = None
    black: str | None = None
    white_elo: int | None = None
    black_elo: int | None = None
    result: str | None = "*"
    date: str | None = ""
    time_control: str | None = ""
    time_class: str | None = "unknown"
    eco: str | None = None
    opening_name: str | None = None
    total_plies: int | None = 0


class ImportBatchRequest(BaseModel):
    games: list[ImportBatchGame]
    auto_analyze: bool = True
    preset: str | None = None


class AnalyzeRequest(BaseModel):
    preset: str | None = None
    custom_depth: int | None = Field(None, ge=8, le=36)


class AnalyzeBatchRequest(BaseModel):
    game_ids: list[str]
    preset: str | None = None
    custom_depth: int | None = Field(None, ge=8, le=36)


class AnalyzeFilteredRequest(BaseModel):
    search: str | None = None
    time_class: str | None = None
    environment: str | None = None
    player: str | None = None
    color: str | None = None
    outcome: str | None = None
    date_from: str | None = None
    date_to: str | None = None
    eco: str | None = None
    endgame_type: str | None = None
    starred: bool | None = None
    has_brilliant: bool | None = None
    min_blunders: int | None = None
    min_acc: float | None = None
    max_acc: float | None = None
    limit: int = Field(25, ge=1, le=200)
    preset: str | None = None
    custom_depth: int | None = Field(None, ge=8, le=36)


class EvaluateMoveRequest(BaseModel):
    fen: str
    uci: str
    depth: int = Field(16, ge=8, le=24)


class PuzzleAttemptRequest(BaseModel):
    solved: bool


class StudyReviewRequest(BaseModel):
    game_id: str
    ply: int
    outcome: str = Field(..., pattern="^(clean|retry|fail)$")
    card_type: str = Field("tactic", pattern="^(tactic|opening|endgame)$")
    position_key: str | None = None


class EndgameStepRequest(BaseModel):
    fen: str
    user_uci: str
    objective: str = Field("convert", pattern="^(convert|defend)$")
    difficulty: str = Field("strong", pattern="^(club|strong|max)$")


class OpeningCheckRequest(BaseModel):
    fen: str
    user_uci: str
    expected_uci: str | None = None


# ── Helpers ──────────────────────────────────────────────────────────────────


def _insert_game(
    data: dict[str, Any],
    source: str = "pgn",
    environment_override: str | None = None,
) -> tuple[str, bool]:
    """Insert game if not already present by (source, external_id). Returns (game_id, created)."""
    import io as _io
    import chess.pgn as _pgn

    ext_id = data.get("external_id")
    with get_conn() as conn:
        if ext_id:
            existing = conn.execute(
                "SELECT id FROM games WHERE source = ? AND external_id = ?",
                (source, ext_id),
            ).fetchone()
            if existing:
                return (existing["id"], False)

        eco = data.get("eco")
        opening_name = data.get("opening_name")
        book_end_ply = int(data.get("book_end_ply") or 0)
        if (not eco or not opening_name) and data.get("pgn"):
            try:
                g_obj = _pgn.read_game(_io.StringIO(data["pgn"]))
                if g_obj is not None:
                    moves = list(g_obj.mainline_moves())
                    m_eco, m_name, m_end = opening_book.match_game_opening(moves)
                    if not eco and m_eco:
                        eco = m_eco
                    if not opening_name and m_name:
                        opening_name = m_name
                    if not book_end_ply and m_end:
                        book_end_ply = m_end
            except Exception:
                pass

        env = (
            environment_override
            if environment_override in ("online", "otb")
            else (
                data.get("environment")
                if data.get("environment") in ("online", "otb")
                else detect_environment(
                    source, data.get("site"), data.get("event"), ext_id
                )
            )
        )
        created_at = _utc_now()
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
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'pending', ?)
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
                env,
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
        return (game_id, True)


def _row_get(row: Any, key: str, default: Any = None) -> Any:
    try:
        val = row[key]
        return default if val is None else val
    except (KeyError, IndexError):
        return default


def _serialize_game_row(
    row: Any, include_pgn: bool = False, include_summary: bool = True
) -> dict[str, Any]:
    tags_raw = _row_get(row, "tags_json", "[]")
    try:
        tags = json.loads(tags_raw) if isinstance(tags_raw, str) else list(tags_raw)
    except (TypeError, json.JSONDecodeError):
        tags = []
    d = {
        "id": row["id"],
        "source": row["source"],
        "external_id": row["external_id"],
        "white": row["white"],
        "black": row["black"],
        "white_elo": row["white_elo"],
        "black_elo": row["black_elo"],
        "result": row["result"],
        "date": row["date"],
        "played_at": _row_get(row, "played_at"),
        "event": _row_get(row, "event"),
        "site": _row_get(row, "site"),
        "round": _row_get(row, "round"),
        "termination": _row_get(row, "termination"),
        "environment": _row_get(row, "environment", "online"),
        "time_control": row["time_control"],
        "time_class": row["time_class"],
        "eco": row["eco"],
        "opening_name": row["opening_name"],
        "total_plies": row["total_plies"],
        "book_end_ply": row["book_end_ply"],
        "middlegame_start_ply": row["middlegame_start_ply"],
        "endgame_start_ply": row["endgame_start_ply"],
        "endgame_type": _row_get(row, "endgame_type"),
        "is_starred": bool(_row_get(row, "is_starred", 0)),
        "tags": tags,
        "notes": _row_get(row, "notes", ""),
        "status": row["status"],
        "error_message": row["error_message"],
        "analysis_depth": row["analysis_depth"],
        "engine_name": row["engine_name"],
        "analyzed_at": row["analyzed_at"],
        "created_at": row["created_at"],
        "white_accuracy": row["white_accuracy"],
        "black_accuracy": row["black_accuracy"],
        "white_acpl": row["white_acpl"],
        "black_acpl": row["black_acpl"],
        "white_est_fide": row["white_est_fide"],
        "black_est_fide": row["black_est_fide"],
        "white_blunders": _row_get(row, "white_blunders"),
        "black_blunders": _row_get(row, "black_blunders"),
        "white_mistakes": _row_get(row, "white_mistakes"),
        "black_mistakes": _row_get(row, "black_mistakes"),
        "white_brilliants": _row_get(row, "white_brilliants"),
        "black_brilliants": _row_get(row, "black_brilliants"),
        "progress": coordinator.get_progress(row["id"]),
    }
    if include_summary:
        d["summary"] = json.loads(row["summary_json"]) if row["summary_json"] else None
    if include_pgn:
        d["pgn"] = row["pgn"]
    return d


# ── System & Settings endpoints ──────────────────────────────────────────────


@app.get("/api/health")
async def health() -> dict[str, Any]:
    hw = detect_hardware()
    engine_name = engine_manager.engine_name
    if engine_name == "Not started" and engine_manager.engine_path.exists():
        try:
            await engine_manager.ensure_analyzer()
            engine_name = engine_manager.engine_name
        except Exception as exc:
            engine_name = f"Error: {exc}"
    return {
        "status": "ok",
        "hardware": hw,
        "engine": {
            "name": engine_name,
            "path": str(engine_manager.engine_path),
            "threads": engine_manager.threads,
            "hash_mb": engine_manager.hash_mb,
            "status": engine_manager.status,
        },
        "openings_loaded": opening_book.count,
    }


@app.get("/api/settings")
async def api_get_settings() -> dict[str, Any]:
    return get_settings()


@app.put("/api/settings")
async def api_update_settings(patch: SettingsPatch) -> dict[str, Any]:
    data = {k: v for k, v in patch.model_dump().items() if v is not None}
    updated = update_settings(data)
    if any(k in data for k in ("threads", "hash_mb", "engine_path")):
        try:
            await engine_manager.configure(
                engine_path=data.get("engine_path"),
                threads=data.get("threads"),
                hash_mb=data.get("hash_mb"),
            )
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"Engine configuration failed: {exc}") from exc
    return updated


# ── Games endpoints ──────────────────────────────────────────────────────────


@app.get("/api/games")
async def list_games(
    search: str | None = None,
    status: str | None = None,
    time_class: str | None = None,
    environment: str | None = None,
    player: str | None = None,
    color: str | None = None,
    outcome: str | None = None,
    date_from: str | None = None,
    date_to: str | None = None,
    eco: str | None = None,
    endgame_type: str | None = None,
    starred: bool | None = None,
    has_brilliant: bool | None = None,
    min_blunders: int | None = None,
    min_acc: float | None = None,
    max_acc: float | None = None,
    sort_by: str = Query("played_at"),
    sort_dir: str = Query("desc"),
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
) -> dict[str, Any]:
    return await asyncio.to_thread(
        query_games_paginated,
        progress_map=coordinator.get_all_progress(),
        search=search,
        status=status,
        time_class=time_class,
        environment=environment,
        player=player,
        color=color,
        outcome=outcome,
        date_from=date_from,
        date_to=date_to,
        eco=eco,
        endgame_type=endgame_type,
        starred=starred,
        has_brilliant=has_brilliant,
        min_blunders=min_blunders,
        min_acc=min_acc,
        max_acc=max_acc,
        sort_by=sort_by,
        sort_dir=sort_dir,
        limit=limit,
        offset=offset,
    )


@app.get("/api/games/{game_id}")
async def get_game(game_id: str) -> dict[str, Any]:
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM games WHERE id = ?", (game_id,)).fetchone()
        if row is None:
            raise HTTPException(status_code=404, detail="Game not found")
        ply_rows = conn.execute(
            "SELECT * FROM plies WHERE game_id = ? ORDER BY ply ASC", (game_id,)
        ).fetchall()

    game = _serialize_game_row(row, include_pgn=True)
    plies: list[dict[str, Any]] = []
    for p in ply_rows:
        plies.append(
            {
                "ply": p["ply"],
                "move_number": p["move_number"],
                "side": p["side"],
                "uci": p["uci"],
                "san": p["san"],
                "fen": p["fen"],
                "eval_cp": p["eval_cp"],
                "mate_in": p["mate_in"],
                "win_pct_white": p["win_pct_white"],
                "best_move_uci": p["best_move_uci"],
                "best_move_san": p["best_move_san"],
                "best_eval_cp": p["best_eval_cp"],
                "best_mate_in": p["best_mate_in"],
                "pv_lines": json.loads(p["pv_json"]) if p["pv_json"] else [],
                "pv_gap_win_pct": p["pv_gap_win_pct"],
                "win_drop": p["win_drop"],
                "cp_loss": p["cp_loss"],
                "accuracy": p["accuracy"],
                "phase": p["phase"],
                "classification": p["classification"],
                "comment": p["comment"],
                "is_key_moment": bool(p["is_key_moment"]),
                "clock_seconds": p["clock_seconds"],
                "time_spent_seconds": p["time_spent_seconds"],
                "depth": p["depth"],
            }
        )
    game["plies"] = plies
    return game


@app.patch("/api/games/{game_id}")
async def patch_game(game_id: str, req: GamePatchRequest) -> dict[str, Any]:
    updates: dict[str, Any] = {}
    if req.environment is not None:
        if req.environment not in ("online", "otb"):
            raise HTTPException(status_code=400, detail="environment must be 'online' or 'otb'")
        updates["environment"] = req.environment
    if req.is_starred is not None:
        updates["is_starred"] = 1 if req.is_starred else 0
    if req.tags is not None:
        clean_tags = [t.strip() for t in req.tags if t and t.strip()]
        updates["tags_json"] = json.dumps(clean_tags)
    if req.notes is not None:
        updates["notes"] = req.notes
    if req.event is not None:
        updates["event"] = req.event
    if req.date is not None:
        updates["date"] = req.date
        pa = normalize_played_at(req.date, None)
        if pa:
            updates["played_at"] = pa

    with get_conn() as conn:
        row = conn.execute("SELECT * FROM games WHERE id = ?", (game_id,)).fetchone()
        if row is None:
            raise HTTPException(status_code=404, detail="Game not found")
        if updates:
            set_clause = ", ".join(f"{k} = ?" for k in updates)
            conn.execute(
                f"UPDATE games SET {set_clause} WHERE id = ?",
                [*updates.values(), game_id],
            )
            row = conn.execute("SELECT * FROM games WHERE id = ?", (game_id,)).fetchone()
    return _serialize_game_row(row, include_pgn=False, include_summary=False)


@app.delete("/api/games/{game_id}")
async def delete_game(game_id: str) -> dict[str, Any]:
    coordinator.remove_game(game_id)
    with get_conn() as conn:
        res = conn.execute("DELETE FROM games WHERE id = ?", (game_id,))
        if res.rowcount == 0:
            raise HTTPException(status_code=404, detail="Game not found")
    return {"deleted": True, "game_id": game_id}


# ── Import endpoints ─────────────────────────────────────────────────────────


@app.post("/api/import/pgn")
async def import_pgn(req: ImportPgnRequest) -> dict[str, Any]:
    parsed = parse_pgn_text(req.pgn)
    if not parsed:
        raise HTTPException(status_code=400, detail="No valid chess games found in PGN text.")
    env_override = req.environment if req.environment in ("online", "otb") else None
    ids: list[str] = []
    created_count = 0
    for item in parsed:
        gid, created = _insert_game(item, source="pgn", environment_override=env_override)
        ids.append(gid)
        if created:
            created_count += 1
        if req.auto_analyze and created:
            await coordinator.enqueue(gid, preset=req.preset)
    return {"game_ids": ids, "created": created_count, "total": len(parsed)}


@app.post("/api/import/sample")
async def import_sample(req: ImportSampleRequest) -> dict[str, Any]:
    ids: list[str] = []
    created_count = 0
    for sample in SAMPLE_GAMES:
        parsed = parse_pgn_text(sample["pgn"])
        if not parsed:
            continue
        item = parsed[0]
        item["external_id"] = sample["external_id"]
        gid, created = _insert_game(item, source="sample")
        ids.append(gid)
        if created:
            created_count += 1
        if req.auto_analyze:
            await coordinator.enqueue(gid, preset=req.preset)
    return {"game_ids": ids, "created": created_count}


def _mark_existing(games: list[dict[str, Any]], source: str) -> list[dict[str, Any]]:
    ext_ids = [g["external_id"] for g in games if g.get("external_id")]
    existing: set[str] = set()
    if ext_ids:
        placeholders = ",".join("?" for _ in ext_ids)
        with get_conn() as conn:
            rows = conn.execute(
                f"SELECT external_id FROM games WHERE source = ? AND external_id IN ({placeholders})",
                [source, *ext_ids],
            ).fetchall()
            existing = {r["external_id"] for r in rows}
    for g in games:
        g["already_imported"] = g.get("external_id") in existing
    return games


@app.get("/api/import/chesscom/{username}")
async def preview_chesscom(username: str, limit: int = Query(30, ge=1, le=100)) -> list[dict[str, Any]]:
    try:
        games = await fetch_chesscom_games(username, limit=limit)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Chess.com fetch failed: {exc}") from exc
    return _mark_existing(games, "chesscom")


@app.get("/api/import/lichess/{username}")
async def preview_lichess(username: str, limit: int = Query(30, ge=1, le=100)) -> list[dict[str, Any]]:
    try:
        games = await fetch_lichess_games(username, limit=limit)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Lichess fetch failed: {exc}") from exc
    return _mark_existing(games, "lichess")


@app.post("/api/import/batch")
async def import_batch(req: ImportBatchRequest) -> dict[str, Any]:
    ids: list[str] = []
    created_count = 0
    for item in req.games:
        data = item.model_dump()
        gid, created = _insert_game(data, source=item.source)
        ids.append(gid)
        if created:
            created_count += 1
        if req.auto_analyze and created:
            await coordinator.enqueue(gid, preset=req.preset)
    return {"game_ids": ids, "created": created_count}


@app.post("/api/import/bulk")
async def import_bulk(req: BulkImportRequest) -> dict[str, Any]:
    if req.source not in ("chesscom", "lichess"):
        raise HTTPException(status_code=400, detail="source must be 'chesscom' or 'lichess'")
    if not req.username.strip():
        raise HTTPException(status_code=400, detail="username is required")
    job_id = import_coordinator.start_bulk_import(
        source=req.source,
        username=req.username.strip(),
        since_date=req.since_date,
        auto_analyze_limit=req.auto_analyze_limit,
        preset=req.preset,
    )
    return {"job_id": job_id}


@app.get("/api/import/jobs")
async def list_import_jobs() -> list[dict[str, Any]]:
    return import_coordinator.get_all_jobs()


@app.get("/api/import/jobs/{job_id}")
async def get_import_job(job_id: str) -> dict[str, Any]:
    job = import_coordinator.get_job(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Import job not found")
    return job


@app.post("/api/import/jobs/{job_id}/cancel")
async def cancel_import_job(job_id: str) -> dict[str, Any]:
    ok = import_coordinator.cancel(job_id)
    if not ok:
        raise HTTPException(status_code=404, detail="Import job not found")
    return {"cancelled": True, "job_id": job_id}


# ── Analysis endpoints ───────────────────────────────────────────────────────


@app.post("/api/games/{game_id}/analyze")
async def analyze_game(game_id: str, req: AnalyzeRequest = AnalyzeRequest()) -> dict[str, Any]:
    with get_conn() as conn:
        row = conn.execute("SELECT id FROM games WHERE id = ?", (game_id,)).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="Game not found")
    await coordinator.enqueue(game_id, preset=req.preset, custom_depth=req.custom_depth)
    return {"queued": True, "game_id": game_id}


@app.post("/api/games/analyze-batch")
async def analyze_batch(req: AnalyzeBatchRequest) -> dict[str, Any]:
    queued: list[str] = []
    for gid in req.game_ids:
        await coordinator.enqueue(gid, preset=req.preset, custom_depth=req.custom_depth)
        queued.append(gid)
    return {"queued": queued}


@app.post("/api/games/analyze-filtered")
async def analyze_filtered(req: AnalyzeFilteredRequest) -> dict[str, Any]:
    ids = await asyncio.to_thread(
        find_unanalyzed_filtered_ids,
        limit=req.limit,
        search=req.search,
        time_class=req.time_class,
        environment=req.environment,
        player=req.player,
        color=req.color,
        outcome=req.outcome,
        date_from=req.date_from,
        date_to=req.date_to,
        eco=req.eco,
        endgame_type=req.endgame_type,
        starred=req.starred,
        has_brilliant=req.has_brilliant,
        min_blunders=req.min_blunders,
        min_acc=req.min_acc,
        max_acc=req.max_acc,
    )
    for gid in ids:
        await coordinator.enqueue(gid, preset=req.preset, custom_depth=req.custom_depth)
    return {"queued": ids, "count": len(ids)}


@app.post("/api/games/{game_id}/cancel")
async def cancel_analysis(game_id: str) -> dict[str, Any]:
    coordinator.cancel(game_id)
    return {"cancelled": True, "game_id": game_id}


@app.post("/api/engine/evaluate-move")
async def evaluate_move(req: EvaluateMoveRequest) -> dict[str, Any]:
    try:
        return await engine_manager.evaluate_single_move(req.fen, req.uci, depth=req.depth)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Engine error: {exc}") from exc


# ── Opening Tree Explorer endpoints ──────────────────────────────────────────


@app.get("/api/openings/position")
async def api_opening_position(
    position_key: str | None = None,
    fen: str | None = None,
    player: str | None = None,
    perspective: str = Query("both"),
    environment: str | None = None,
    time_class: str | None = None,
    date_from: str | None = None,
    date_to: str | None = None,
    min_opp_elo: int | None = None,
    max_opp_elo: int | None = None,
) -> dict[str, Any]:
    try:
        return await asyncio.to_thread(
            query_position,
            position_key=position_key,
            fen=fen,
            player=player,
            perspective=perspective,
            environment=environment,
            time_class=time_class,
            date_from=date_from,
            date_to=date_to,
            min_opp_elo=min_opp_elo,
            max_opp_elo=max_opp_elo,
            opening_book=opening_book,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/api/openings/subtree")
async def api_opening_subtree(
    position_key: str | None = None,
    fen: str | None = None,
    max_depth: int = Query(4, ge=1, le=8),
    min_games: int = Query(2, ge=1, le=100),
    max_nodes: int = Query(400, ge=1, le=1000),
    player: str | None = None,
    perspective: str = Query("both"),
    environment: str | None = None,
    time_class: str | None = None,
    date_from: str | None = None,
    date_to: str | None = None,
    min_opp_elo: int | None = None,
    max_opp_elo: int | None = None,
) -> dict[str, Any]:
    try:
        return await asyncio.to_thread(
            query_subtree,
            position_key=position_key,
            fen=fen,
            max_depth=max_depth,
            min_games=min_games,
            max_nodes=max_nodes,
            player=player,
            perspective=perspective,
            environment=environment,
            time_class=time_class,
            date_from=date_from,
            date_to=date_to,
            min_opp_elo=min_opp_elo,
            max_opp_elo=max_opp_elo,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/api/openings/masters")
async def api_opening_masters(fen: str = Query(...)) -> dict[str, Any]:
    return await fetch_lichess_masters(fen)


# ── Insights & Blunder Drills endpoints ──────────────────────────────────────


@app.get("/api/insights")
async def api_insights(
    player: str | None = None,
    color: str | None = None,
    time_class: str | None = None,
    environment: str | None = None,
    limit: int = Query(100, ge=1, le=500),
) -> dict[str, Any]:
    return await asyncio.to_thread(
        compute_insights,
        player=player,
        color=color,
        time_class=time_class,
        environment=environment,
        limit=limit,
    )


@app.post("/api/puzzles/{game_id}/{ply}/attempt")
async def puzzle_attempt(game_id: str, ply: int, req: PuzzleAttemptRequest) -> dict[str, Any]:
    outcome = "clean" if req.solved else "fail"
    res = await asyncio.to_thread(
        record_study_review, game_id=game_id, ply=ply, outcome=outcome, card_type="tactic"
    )
    return res


# ── Studies & Spaced Repetition endpoints ────────────────────────────────────


@app.get("/api/studies")
async def api_get_studies(
    player: str | None = None,
    color: str | None = None,
    environment: str | None = None,
    time_class: str | None = None,
    due_only: bool = False,
) -> dict[str, Any]:
    return await asyncio.to_thread(
        get_studies,
        player=player,
        color=color,
        environment=environment,
        time_class=time_class,
        due_only=due_only,
    )


@app.post("/api/studies/review")
async def api_study_review(req: StudyReviewRequest) -> dict[str, Any]:
    return await asyncio.to_thread(
        record_study_review,
        game_id=req.game_id,
        ply=req.ply,
        outcome=req.outcome,
        card_type=req.card_type,
        position_key=req.position_key,
    )


@app.post("/api/studies/endgame/step")
async def api_endgame_step(req: EndgameStepRequest) -> dict[str, Any]:
    try:
        settings = get_settings()
        return await evaluate_endgame_step(
            fen=req.fen,
            user_uci=req.user_uci,
            objective=req.objective,
            difficulty=req.difficulty,
            engine_manager=engine_manager,
            settings=settings,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Endgame engine error: {exc}") from exc


@app.post("/api/studies/opening/check")
async def api_opening_check(req: OpeningCheckRequest) -> dict[str, Any]:
    if req.expected_uci and req.user_uci == req.expected_uci:
        return {"verdict": "best", "win_drop": 0.0, "best_uci": req.expected_uci}
    try:
        res = await engine_manager.evaluate_single_move(req.fen, req.user_uci, depth=14)
        return res
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


# ── WebSockets ───────────────────────────────────────────────────────────────


@app.websocket("/ws/analysis")
async def ws_analysis(ws: WebSocket) -> None:
    await ws.accept()
    q = coordinator.subscribe()
    try:
        # Send current snapshot immediately
        await ws.send_json({
            "type": "snapshot",
            "jobs": coordinator.get_all_progress(),
            "import_jobs": import_coordinator.get_all_jobs(),
        })
        while True:
            event = await q.get()
            if "type" in event:
                await ws.send_json(event)
            else:
                await ws.send_json({"type": "progress", **event})
    except (WebSocketDisconnect, asyncio.CancelledError):
        pass
    finally:
        coordinator.unsubscribe(q)


@app.websocket("/ws/explore")
async def ws_explore(ws: WebSocket) -> None:
    await ws.accept()
    current_task: asyncio.Task[None] | None = None

    async def _run_stream(fen: str, multipv: int) -> None:
        try:
            async for snap in engine_manager.stream_position(fen, multipv=multipv, max_depth=28):
                await ws.send_json(snap)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            try:
                await ws.send_json({"error": str(exc), "fen": fen})
            except Exception:
                pass

    try:
        while True:
            msg = await ws.receive_json()
            action = msg.get("action", "analyze")
            if current_task and not current_task.done():
                current_task.cancel()
                try:
                    await current_task
                except asyncio.CancelledError:
                    pass
                current_task = None
            if action == "stop":
                continue
            fen = msg.get("fen")
            multipv = int(msg.get("multipv") or 3)
            if fen:
                current_task = asyncio.create_task(_run_stream(fen, multipv))
    except (WebSocketDisconnect, asyncio.CancelledError):
        pass
    finally:
        if current_task and not current_task.done():
            current_task.cancel()


# ── Serve built frontend SPA ─────────────────────────────────────────────────

if (FRONTEND_DIST_DIR / "assets").exists():
    app.mount(
        "/assets",
        StaticFiles(directory=str(FRONTEND_DIST_DIR / "assets")),
        name="assets",
    )


@app.get("/{full_path:path}")
async def serve_spa(full_path: str):
    if full_path.startswith(("api/", "ws/")):
        raise HTTPException(status_code=404, detail="Not found")
    index_file = FRONTEND_DIST_DIR / "index.html"
    if not index_file.exists():
        return {"message": "Frontend not built yet. Run npm run build in frontend/."}
    candidate = FRONTEND_DIST_DIR / full_path
    if full_path and candidate.is_file():
        return FileResponse(str(candidate))
    return FileResponse(str(index_file))
