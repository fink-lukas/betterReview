"""Server-side SQLite filtering, multi-column sorting, and pagination for Library."""

from __future__ import annotations

import json
from typing import Any

from .db import get_conn, get_settings

SUMMARY_COLUMNS = (
    "id, source, external_id, white, black, white_elo, black_elo, result, date, "
    "played_at, event, site, round, termination, environment, time_control, time_class, "
    "eco, opening_name, total_plies, book_end_ply, middlegame_start_ply, endgame_start_ply, "
    "endgame_type, is_starred, tags_json, notes, status, error_message, analysis_depth, "
    "engine_name, analyzed_at, created_at, white_accuracy, black_accuracy, white_acpl, "
    "black_acpl, white_est_fide, black_est_fide, white_blunders, black_blunders, "
    "white_mistakes, black_mistakes, white_brilliants, black_brilliants"
)

ALLOWED_SORT_BY = {
    "played_at",
    "created_at",
    "my_accuracy",
    "max_accuracy",
    "my_fide",
    "max_fide",
    "opponent_elo",
    "total_plies",
    "my_blunders",
    "eco",
}


def _resolve_target_players(player: str | None) -> list[str]:
    if player and player.strip():
        return [player.strip().lower()]
    settings = get_settings()
    return [u.strip().lower() for u in (settings.get("my_usernames") or []) if u and u.strip()]


def _side_match_sql(players: list[str], col: str) -> tuple[str, list[Any]]:
    if not players:
        return ("0", [])
    placeholders = ",".join("?" for _ in players)
    return (f"LOWER(COALESCE({col}, '')) IN ({placeholders})", list(players))


def _build_where_and_order(
    *,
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
    sort_by: str = "played_at",
    sort_dir: str = "desc",
) -> tuple[str, list[Any], str, list[Any]]:
    clauses: list[str] = ["1=1"]
    params: list[Any] = []

    players = _resolve_target_players(player)
    is_w_sql, is_w_params = _side_match_sql(players, "white")
    is_b_sql, is_b_params = _side_match_sql(players, "black")

    if status and status != "all":
        clauses.append("status = ?")
        params.append(status)

    if time_class and time_class != "all":
        clauses.append("time_class = ?")
        params.append(time_class)

    if environment and environment in ("online", "otb"):
        clauses.append("environment = ?")
        params.append(environment)

    if search and search.strip():
        like = f"%{search.strip()}%"
        clauses.append(
            "(white LIKE ? OR black LIKE ? OR COALESCE(opening_name,'') LIKE ? "
            "OR COALESCE(eco,'') LIKE ? OR COALESCE(event,'') LIKE ? "
            "OR COALESCE(tags_json,'') LIKE ? OR COALESCE(notes,'') LIKE ?)"
        )
        params.extend([like] * 7)

    if date_from and date_from.strip():
        df = date_from.strip().replace(".", "-")
        clauses.append("SUBSTR(COALESCE(played_at, REPLACE(date,'.','-'), created_at), 1, 10) >= ?")
        params.append(df)

    if date_to and date_to.strip():
        dt = date_to.strip().replace(".", "-")
        clauses.append("SUBSTR(COALESCE(played_at, REPLACE(date,'.','-'), created_at), 1, 10) <= ?")
        params.append(dt)

    if eco and eco.strip():
        clauses.append("UPPER(COALESCE(eco, '')) LIKE ?")
        params.append(f"{eco.strip().upper()}%")

    if endgame_type and endgame_type != "all":
        clauses.append("endgame_type = ?")
        params.append(endgame_type)

    if starred is True:
        clauses.append("is_starred = 1")
    elif starred is False:
        clauses.append("is_starred = 0")

    if has_brilliant is True:
        clauses.append("(COALESCE(white_brilliants, 0) + COALESCE(black_brilliants, 0)) > 0")
    elif has_brilliant is False:
        clauses.append("(COALESCE(white_brilliants, 0) + COALESCE(black_brilliants, 0)) = 0")

    if min_blunders is not None:
        if players:
            clauses.append(
                f"(CASE WHEN {is_w_sql} THEN COALESCE(white_blunders, 0) "
                f"WHEN {is_b_sql} THEN COALESCE(black_blunders, 0) "
                f"ELSE COALESCE(white_blunders, 0) + COALESCE(black_blunders, 0) END) >= ?"
            )
            params.extend(is_w_params + is_b_params + [int(min_blunders)])
        else:
            clauses.append("(COALESCE(white_blunders, 0) + COALESCE(black_blunders, 0)) >= ?")
            params.append(int(min_blunders))

    # Player-relative filters
    if players:
        if color == "white":
            clauses.append(is_w_sql)
            params.extend(is_w_params)
        elif color == "black":
            clauses.append(is_b_sql)
            params.extend(is_b_params)
        elif player and player.strip():
            clauses.append(f"({is_w_sql} OR {is_b_sql})")
            params.extend(is_w_params + is_b_params)

        if outcome == "win":
            clauses.append(
                f"(({is_w_sql} AND result = '1-0') OR ({is_b_sql} AND result = '0-1'))"
            )
            params.extend(is_w_params + is_b_params)
        elif outcome == "loss":
            clauses.append(
                f"(({is_w_sql} AND result = '0-1') OR ({is_b_sql} AND result = '1-0'))"
            )
            params.extend(is_w_params + is_b_params)
        elif outcome == "draw":
            clauses.append(f"(({is_w_sql} OR {is_b_sql}) AND result = '1/2-1/2')")
            params.extend(is_w_params + is_b_params)
    elif outcome == "win":
        clauses.append("result = '1-0'")
    elif outcome == "loss":
        clauses.append("result = '0-1'")
    elif outcome == "draw":
        clauses.append("result = '1/2-1/2'")

    # Accuracy range expression
    if min_acc is not None or max_acc is not None:
        if players:
            acc_expr = (
                f"(CASE WHEN {is_w_sql} THEN white_accuracy "
                f"WHEN {is_b_sql} THEN black_accuracy ELSE NULL END)"
            )
            acc_params = is_w_params + is_b_params
        else:
            acc_expr = "MAX(COALESCE(white_accuracy, -1), COALESCE(black_accuracy, -1))"
            acc_params = []
        if min_acc is not None:
            clauses.append(f"({acc_expr} IS NOT NULL AND {acc_expr} >= ?)")
            params.extend(acc_params + acc_params + [float(min_acc)])
        if max_acc is not None:
            clauses.append(f"({acc_expr} IS NOT NULL AND {acc_expr} <= ?)")
            params.extend(acc_params + acc_params + [float(max_acc)])

    where_sql = " AND ".join(clauses)

    # Order expression (strictly whitelisted)
    norm_sort = sort_by if sort_by in ALLOWED_SORT_BY else "played_at"
    direction = "ASC" if sort_dir.lower() == "asc" else "DESC"
    order_params: list[Any] = []

    if norm_sort == "played_at":
        order_expr = "COALESCE(played_at, REPLACE(date, '.', '-'), created_at)"
    elif norm_sort == "created_at":
        order_expr = "created_at"
    elif norm_sort == "max_accuracy":
        order_expr = "MAX(COALESCE(white_accuracy, -1), COALESCE(black_accuracy, -1))"
    elif norm_sort == "max_fide":
        order_expr = "MAX(COALESCE(white_est_fide, -1), COALESCE(black_est_fide, -1))"
    elif norm_sort == "total_plies":
        order_expr = "total_plies"
    elif norm_sort == "eco":
        order_expr = "COALESCE(eco, 'ZZZ')"
    elif norm_sort == "my_accuracy":
        if players:
            order_expr = (
                f"(CASE WHEN {is_w_sql} THEN white_accuracy "
                f"WHEN {is_b_sql} THEN black_accuracy ELSE NULL END)"
            )
            order_params.extend(is_w_params + is_b_params)
        else:
            order_expr = "MAX(COALESCE(white_accuracy, -1), COALESCE(black_accuracy, -1))"
    elif norm_sort == "my_fide":
        if players:
            order_expr = (
                f"(CASE WHEN {is_w_sql} THEN white_est_fide "
                f"WHEN {is_b_sql} THEN black_est_fide ELSE NULL END)"
            )
            order_params.extend(is_w_params + is_b_params)
        else:
            order_expr = "MAX(COALESCE(white_est_fide, -1), COALESCE(black_est_fide, -1))"
    elif norm_sort == "opponent_elo":
        if players:
            order_expr = (
                f"(CASE WHEN {is_w_sql} THEN black_elo "
                f"WHEN {is_b_sql} THEN white_elo ELSE NULL END)"
            )
            order_params.extend(is_w_params + is_b_params)
        else:
            order_expr = "MAX(COALESCE(white_elo, -1), COALESCE(black_elo, -1))"
    else:  # my_blunders
        if players:
            order_expr = (
                f"(CASE WHEN {is_w_sql} THEN white_blunders "
                f"WHEN {is_b_sql} THEN black_blunders ELSE NULL END)"
            )
            order_params.extend(is_w_params + is_b_params)
        else:
            order_expr = "(COALESCE(white_blunders, 0) + COALESCE(black_blunders, 0))"

    null_order = f"CASE WHEN {order_expr} IS NULL THEN 1 ELSE 0 END ASC"
    # Note: order_expr appears twice when using null_order, so duplicate order_params
    full_order_params = order_params + order_params
    order_sql = f"{null_order}, {order_expr} {direction}, created_at DESC"
    return where_sql, params, order_sql, full_order_params


def _serialize_summary_row(row: Any, progress: dict[str, Any] | None) -> dict[str, Any]:
    tags_raw = row["tags_json"] or "[]"
    try:
        tags = json.loads(tags_raw)
    except (TypeError, json.JSONDecodeError):
        tags = []
    return {
        "id": row["id"],
        "source": row["source"],
        "external_id": row["external_id"],
        "white": row["white"],
        "black": row["black"],
        "white_elo": row["white_elo"],
        "black_elo": row["black_elo"],
        "result": row["result"],
        "date": row["date"],
        "played_at": row["played_at"],
        "event": row["event"],
        "site": row["site"],
        "round": row["round"],
        "termination": row["termination"],
        "environment": row["environment"],
        "time_control": row["time_control"],
        "time_class": row["time_class"],
        "eco": row["eco"],
        "opening_name": row["opening_name"],
        "total_plies": row["total_plies"],
        "book_end_ply": row["book_end_ply"],
        "middlegame_start_ply": row["middlegame_start_ply"],
        "endgame_start_ply": row["endgame_start_ply"],
        "endgame_type": row["endgame_type"],
        "is_starred": bool(row["is_starred"]),
        "tags": tags,
        "notes": row["notes"] or "",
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
        "white_blunders": row["white_blunders"],
        "black_blunders": row["black_blunders"],
        "white_mistakes": row["white_mistakes"],
        "black_mistakes": row["black_mistakes"],
        "white_brilliants": row["white_brilliants"],
        "black_brilliants": row["black_brilliants"],
        "progress": progress,
    }


def query_games_paginated(
    *,
    progress_map: dict[str, dict[str, Any]] | None = None,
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
    sort_by: str = "played_at",
    sort_dir: str = "desc",
    limit: int = 100,
    offset: int = 0,
) -> dict[str, Any]:
    clamped_limit = max(1, min(500, int(limit)))
    clamped_offset = max(0, int(offset))

    where_sql, where_params, order_sql, order_params = _build_where_and_order(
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
    )

    players = _resolve_target_players(player)
    is_w_sql, is_w_params = _side_match_sql(players, "white")
    is_b_sql, is_b_params = _side_match_sql(players, "black")

    if players:
        stats_sql = f"""
            SELECT
                COUNT(*) AS total,
                SUM(CASE WHEN status = 'completed' THEN 1 ELSE 0 END) AS analyzed,
                SUM(CASE WHEN status = 'pending' THEN 1 ELSE 0 END) AS pending,
                SUM(CASE WHEN ({is_w_sql} AND result = '1-0') OR ({is_b_sql} AND result = '0-1') THEN 1 ELSE 0 END) AS wins,
                SUM(CASE WHEN ({is_w_sql} OR {is_b_sql}) AND result = '1/2-1/2' THEN 1 ELSE 0 END) AS draws,
                SUM(CASE WHEN ({is_w_sql} AND result = '0-1') OR ({is_b_sql} AND result = '1-0') THEN 1 ELSE 0 END) AS losses,
                AVG(CASE WHEN status = 'completed' THEN (CASE WHEN {is_w_sql} THEN white_accuracy WHEN {is_b_sql} THEN black_accuracy ELSE NULL END) ELSE NULL END) AS avg_accuracy,
                AVG(CASE WHEN status = 'completed' THEN (CASE WHEN {is_w_sql} THEN white_est_fide WHEN {is_b_sql} THEN black_est_fide ELSE NULL END) ELSE NULL END) AS avg_fide,
                SUM(CASE WHEN {is_w_sql} THEN COALESCE(white_brilliants, 0) WHEN {is_b_sql} THEN COALESCE(black_brilliants, 0) ELSE 0 END) AS total_brilliants,
                SUM(CASE WHEN {is_w_sql} THEN COALESCE(white_blunders, 0) WHEN {is_b_sql} THEN COALESCE(black_blunders, 0) ELSE 0 END) AS total_blunders
            FROM games WHERE {where_sql}
        """
        stats_params = (
            is_w_params + is_b_params  # wins
            + is_w_params + is_b_params  # draws
            + is_w_params + is_b_params  # losses
            + is_w_params + is_b_params  # avg_accuracy
            + is_w_params + is_b_params  # avg_fide
            + is_w_params + is_b_params  # total_brilliants
            + is_w_params + is_b_params  # total_blunders
            + where_params
        )
    else:
        stats_sql = f"""
            SELECT
                COUNT(*) AS total,
                SUM(CASE WHEN status = 'completed' THEN 1 ELSE 0 END) AS analyzed,
                SUM(CASE WHEN status = 'pending' THEN 1 ELSE 0 END) AS pending,
                SUM(CASE WHEN result = '1-0' THEN 1 ELSE 0 END) AS wins,
                SUM(CASE WHEN result = '1/2-1/2' THEN 1 ELSE 0 END) AS draws,
                SUM(CASE WHEN result = '0-1' THEN 1 ELSE 0 END) AS losses,
                AVG(CASE WHEN status = 'completed' THEN (COALESCE(white_accuracy, black_accuracy) + COALESCE(black_accuracy, white_accuracy)) / 2.0 ELSE NULL END) AS avg_accuracy,
                AVG(CASE WHEN status = 'completed' THEN (COALESCE(white_est_fide, black_est_fide) + COALESCE(black_est_fide, white_est_fide)) / 2.0 ELSE NULL END) AS avg_fide,
                SUM(COALESCE(white_brilliants, 0) + COALESCE(black_brilliants, 0)) AS total_brilliants,
                SUM(COALESCE(white_blunders, 0) + COALESCE(black_blunders, 0)) AS total_blunders
            FROM games WHERE {where_sql}
        """
        stats_params = list(where_params)

    with get_conn() as conn:
        st = conn.execute(stats_sql, stats_params).fetchone()
        total = int(st["total"] or 0)
        rows = conn.execute(
            f"SELECT {SUMMARY_COLUMNS} FROM games WHERE {where_sql} "
            f"ORDER BY {order_sql} LIMIT ? OFFSET ?",
            [*where_params, *order_params, clamped_limit, clamped_offset],
        ).fetchall()

    wins = int(st["wins"] or 0)
    draws = int(st["draws"] or 0)
    losses = int(st["losses"] or 0)
    decided = wins + draws + losses
    win_rate = round(100.0 * wins / decided, 1) if decided > 0 else 0.0
    stats_out = {
        "total": total,
        "analyzed": int(st["analyzed"] or 0),
        "pending": int(st["pending"] or 0),
        "wins": wins,
        "draws": draws,
        "losses": losses,
        "win_rate": win_rate,
        "avg_accuracy": round(float(st["avg_accuracy"]), 1) if st["avg_accuracy"] is not None else None,
        "avg_fide": int(round(float(st["avg_fide"]))) if st["avg_fide"] is not None else None,
        "total_brilliants": int(st["total_brilliants"] or 0),
        "total_blunders": int(st["total_blunders"] or 0),
        "player_scoped": bool(players),
    }

    pm = progress_map or {}
    items = [_serialize_summary_row(r, pm.get(r["id"])) for r in rows]
    return {
        "items": items,
        "total": total,
        "limit": clamped_limit,
        "offset": clamped_offset,
        "stats": stats_out,
    }


def find_unanalyzed_filtered_ids(
    *,
    limit: int = 25,
    **filters: Any,
) -> list[str]:
    clamped_limit = max(1, min(200, int(limit)))
    filters["status"] = "pending"
    where_sql, where_params, order_sql, order_params = _build_where_and_order(**filters)
    with get_conn() as conn:
        rows = conn.execute(
            f"SELECT id FROM games WHERE {where_sql} ORDER BY {order_sql} LIMIT ?",
            [*where_params, *order_params, clamped_limit],
        ).fetchall()
    return [r["id"] for r in rows]
