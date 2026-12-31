"""Opening transition indexing and transposition-aware Opening Tree Explorer queries."""

from __future__ import annotations

import io
import sqlite3
from collections import OrderedDict, defaultdict
from typing import Any

import chess
import chess.pgn
import httpx

from .db import get_conn, get_settings
from .openings import OpeningBook

OPENING_TREE_MAX_PLY = 30
MISTAKE_CLASSES = {"inaccuracy", "miss", "mistake", "blunder"}
_MASTERS_CACHE: OrderedDict[str, dict[str, Any]] = OrderedDict()
_MASTERS_CACHE_MAX = 500


def extract_opening_transitions(
    game_id: str, pgn_text: str, max_ply: int = OPENING_TREE_MAX_PLY
) -> list[tuple[str, int, str, str, str, str, str]]:
    """Replay up to `max_ply` half-moves and return opening_transitions rows."""
    if not pgn_text or not pgn_text.strip():
        return []
    game = chess.pgn.read_game(io.StringIO(pgn_text))
    if game is None:
        return []

    board = game.board()
    rows: list[tuple[str, int, str, str, str, str, str]] = []
    for ply_idx, move in enumerate(game.mainline_moves(), start=1):
        if ply_idx > max_ply:
            break
        if move not in board.legal_moves:
            break
        pos_key = board.epd()
        side = "white" if board.turn == chess.WHITE else "black"
        san = board.san(move)
        uci = move.uci()
        board.push(move)
        next_key = board.epd()
        rows.append((game_id, ply_idx, pos_key, next_key, uci, san, side))
    return rows


def index_game_transitions(
    conn: sqlite3.Connection,
    game_id: str,
    pgn_text: str,
    max_ply: int = OPENING_TREE_MAX_PLY,
) -> int:
    """Idempotently replace opening_transitions rows for `game_id`."""
    rows = extract_opening_transitions(game_id, pgn_text, max_ply=max_ply)
    conn.execute("DELETE FROM opening_transitions WHERE game_id = ?", (game_id,))
    if rows:
        conn.executemany(
            """
            INSERT OR REPLACE INTO opening_transitions (
                game_id, ply, position_key, next_position_key, move_uci, move_san, side
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            rows,
        )
    return len(rows)


def _normalize_position(
    position_key: str | None = None, fen: str | None = None
) -> tuple[str, str, str]:
    """Return (epd_key, full_fen, turn_side)."""
    if fen and fen.strip():
        board = chess.Board(fen.strip())
    elif position_key and position_key.strip():
        parts = position_key.strip().split()
        raw_fen = position_key.strip() if len(parts) >= 6 else f"{' '.join(parts[:4])} 0 1"
        board = chess.Board(raw_fen)
    else:
        board = chess.Board()
    turn = "white" if board.turn == chess.WHITE else "black"
    return board.epd(), board.fen(), turn


def _resolve_players(player: str | None) -> list[str]:
    if player and player.strip():
        return [player.strip().lower()]
    settings = get_settings()
    return [u.strip().lower() for u in (settings.get("my_usernames") or []) if u and u.strip()]


def _build_game_filters(
    *,
    players: list[str],
    perspective: str = "both",
    environment: str | None = None,
    time_class: str | None = None,
    date_from: str | None = None,
    date_to: str | None = None,
    min_opp_elo: int | None = None,
    max_opp_elo: int | None = None,
) -> tuple[str, list[Any]]:
    clauses: list[str] = ["1=1"]
    params: list[Any] = []

    if environment and environment in ("online", "otb"):
        clauses.append("g.environment = ?")
        params.append(environment)
    if time_class and time_class != "all":
        clauses.append("g.time_class = ?")
        params.append(time_class)
    if date_from and date_from.strip():
        df = date_from.strip().replace(".", "-")
        clauses.append("SUBSTR(COALESCE(g.played_at, REPLACE(g.date,'.','-'), g.created_at), 1, 10) >= ?")
        params.append(df)
    if date_to and date_to.strip():
        dt = date_to.strip().replace(".", "-")
        clauses.append("SUBSTR(COALESCE(g.played_at, REPLACE(g.date,'.','-'), g.created_at), 1, 10) <= ?")
        params.append(dt)

    if players:
        ph = ",".join("?" for _ in players)
        w_match = f"LOWER(COALESCE(g.white,'')) IN ({ph})"
        b_match = f"LOWER(COALESCE(g.black,'')) IN ({ph})"
        if perspective == "white":
            clauses.append(w_match)
            params.extend(players)
            if min_opp_elo is not None:
                clauses.append("g.black_elo >= ?")
                params.append(int(min_opp_elo))
            if max_opp_elo is not None:
                clauses.append("g.black_elo <= ?")
                params.append(int(max_opp_elo))
        elif perspective == "black":
            clauses.append(b_match)
            params.extend(players)
            if min_opp_elo is not None:
                clauses.append("g.white_elo >= ?")
                params.append(int(min_opp_elo))
            if max_opp_elo is not None:
                clauses.append("g.white_elo <= ?")
                params.append(int(max_opp_elo))
        else:
            clauses.append(f"({w_match} OR {b_match})")
            params.extend(players + players)
            if min_opp_elo is not None:
                clauses.append(
                    f"(CASE WHEN {w_match} THEN g.black_elo ELSE g.white_elo END) >= ?"
                )
                params.extend(players + [int(min_opp_elo)])
            if max_opp_elo is not None:
                clauses.append(
                    f"(CASE WHEN {w_match} THEN g.black_elo ELSE g.white_elo END) <= ?"
                )
                params.extend(players + [int(max_opp_elo)])

    return " AND ".join(clauses), params


def _game_side_for_perspective(
    row: Any, players: list[str], perspective: str
) -> str:
    if perspective in ("white", "black"):
        return perspective
    if players:
        w = (row["white"] or "").lower()
        b = (row["black"] or "").lower()
        if w in players and b not in players:
            return "white"
        if b in players and w not in players:
            return "black"
    return "white"


def _tally_score(
    white_wins: int, draws: int, black_wins: int, pov: str
) -> tuple[int, int, int, float]:
    total = white_wins + draws + black_wins
    if pov == "black":
        pw, pd, pl = black_wins, draws, white_wins
    else:
        pw, pd, pl = white_wins, draws, black_wins
    score = round(100.0 * (pw + 0.5 * pd) / total, 1) if total > 0 else 0.0
    return pw, pd, pl, score


def query_position(
    *,
    position_key: str | None = None,
    fen: str | None = None,
    player: str | None = None,
    perspective: str = "both",
    environment: str | None = None,
    time_class: str | None = None,
    date_from: str | None = None,
    date_to: str | None = None,
    min_opp_elo: int | None = None,
    max_opp_elo: int | None = None,
    opening_book: OpeningBook | None = None,
) -> dict[str, Any]:
    pos_key, full_fen, turn = _normalize_position(position_key, fen)
    players = _resolve_players(player)
    using_all_sides = not players and perspective == "both"
    norm_persp = perspective if perspective in ("white", "black") else "both"

    where_sql, where_params = _build_game_filters(
        players=players,
        perspective=norm_persp,
        environment=environment,
        time_class=time_class,
        date_from=date_from,
        date_to=date_to,
        min_opp_elo=min_opp_elo,
        max_opp_elo=max_opp_elo,
    )

    sql = f"""
        SELECT
            ot.game_id, ot.ply, ot.move_uci, ot.move_san, ot.next_position_key, ot.side,
            g.white, g.black, g.white_elo, g.black_elo, g.result, g.date, g.played_at,
            g.time_class, g.environment, g.white_accuracy, g.black_accuracy, g.status,
            p.eval_cp, p.classification
        FROM opening_transitions ot
        JOIN games g ON g.id = ot.game_id
        LEFT JOIN plies p ON p.game_id = ot.game_id AND p.ply = ot.ply
        WHERE ot.position_key = ? AND {where_sql}
        ORDER BY COALESCE(g.played_at, REPLACE(g.date, '.', '-'), g.created_at) DESC
    """
    with get_conn() as conn:
        rows = conn.execute(sql, [pos_key, *where_params]).fetchall()

    # Deduplicate same game reaching the same position via repetition within summary
    seen_games: set[str] = set()
    total_w = total_d = total_b = 0
    total_pw = total_pd = total_pl = 0
    opp_elos: list[int] = []
    evals_white: list[int] = []
    analyzed_games: set[str] = set()
    matching_games: list[dict[str, Any]] = []

    move_buckets: dict[str, dict[str, Any]] = {}
    pov_for_summary = norm_persp if norm_persp in ("white", "black") else "white"

    for r in rows:
        gid = r["game_id"]
        side_pov = _game_side_for_perspective(r, players, norm_persp)
        res = r["result"]
        is_ww = res == "1-0"
        is_bw = res == "0-1"
        is_dr = res == "1/2-1/2"

        if gid not in seen_games:
            seen_games.add(gid)
            if is_ww:
                total_w += 1
            elif is_bw:
                total_b += 1
            elif is_dr:
                total_d += 1
            if side_pov == "white":
                if is_ww:
                    total_pw += 1
                elif is_dr:
                    total_pd += 1
                elif is_bw:
                    total_pl += 1
                if r["black_elo"]:
                    opp_elos.append(int(r["black_elo"]))
            else:
                if is_bw:
                    total_pw += 1
                elif is_dr:
                    total_pd += 1
                elif is_ww:
                    total_pl += 1
                if r["white_elo"]:
                    opp_elos.append(int(r["white_elo"]))
            if r["status"] == "completed":
                analyzed_games.add(gid)
            if len(matching_games) < 15:
                matching_games.append(
                    {
                        "game_id": gid,
                        "hit_ply": r["ply"],
                        "white": r["white"],
                        "black": r["black"],
                        "white_elo": r["white_elo"],
                        "black_elo": r["black_elo"],
                        "result": res,
                        "date": (r["played_at"] or r["date"] or "")[:10],
                        "time_class": r["time_class"],
                        "environment": r["environment"],
                        "white_accuracy": r["white_accuracy"],
                        "black_accuracy": r["black_accuracy"],
                        "status": r["status"],
                    }
                )

        uci = r["move_uci"]
        mb = move_buckets.get(uci)
        if mb is None:
            book_hit = (
                opening_book.lookup_position_key(r["next_position_key"])
                if opening_book is not None
                else None
            )
            mb = {
                "move_uci": uci,
                "move_san": r["move_san"],
                "next_position_key": r["next_position_key"],
                "games": 0,
                "white_wins": 0,
                "draws": 0,
                "black_wins": 0,
                "pw": 0,
                "pd": 0,
                "pl": 0,
                "opp_elos": [],
                "evals_white": [],
                "analyzed_count": 0,
                "mistake_count": 0,
                "book_name": book_hit[1] if book_hit else None,
                "seen_games": set(),
            }
            move_buckets[uci] = mb

        if gid in mb["seen_games"]:
            continue
        mb["seen_games"].add(gid)

        mb["games"] += 1
        if is_ww:
            mb["white_wins"] += 1
        elif is_bw:
            mb["black_wins"] += 1
        elif is_dr:
            mb["draws"] += 1

        if side_pov == "white":
            if is_ww:
                mb["pw"] += 1
            elif is_dr:
                mb["pd"] += 1
            elif is_bw:
                mb["pl"] += 1
            if r["black_elo"]:
                mb["opp_elos"].append(int(r["black_elo"]))
        else:
            if is_bw:
                mb["pw"] += 1
            elif is_dr:
                mb["pd"] += 1
            elif is_ww:
                mb["pl"] += 1
            if r["white_elo"]:
                mb["opp_elos"].append(int(r["white_elo"]))

        if r["eval_cp"] is not None:
            mb["evals_white"].append(int(r["eval_cp"]))
            evals_white.append(int(r["eval_cp"]))
            mb["analyzed_count"] += 1
        if r["classification"] in MISTAKE_CLASSES:
            mb["mistake_count"] += 1

    total_transitions = sum(mb["games"] for mb in move_buckets.values())
    is_user_turn = (
        (norm_persp == turn)
        if norm_persp in ("white", "black")
        else True
    )

    played_ucis = set(move_buckets.keys())
    moves_out: list[dict[str, Any]] = []
    for mb in move_buckets.values():
        g_cnt = mb["games"]
        p_tot = mb["pw"] + mb["pd"] + mb["pl"]
        score_pct = round(100.0 * (mb["pw"] + 0.5 * mb["pd"]) / p_tot, 1) if p_tot else 0.0
        moves_out.append(
            {
                "move_uci": mb["move_uci"],
                "move_san": mb["move_san"],
                "next_position_key": mb["next_position_key"],
                "games": g_cnt,
                "share_pct": round(100.0 * g_cnt / max(1, total_transitions), 1),
                "white_wins": mb["white_wins"],
                "draws": mb["draws"],
                "black_wins": mb["black_wins"],
                "score_pct": score_pct,
                "avg_opp_elo": round(sum(mb["opp_elos"]) / len(mb["opp_elos"]))
                if mb["opp_elos"]
                else None,
                "avg_eval_cp": round(sum(mb["evals_white"]) / len(mb["evals_white"]))
                if mb["evals_white"]
                else None,
                "analyzed_count": mb["analyzed_count"],
                "mistake_count": mb["mistake_count"],
                "is_user_turn": is_user_turn,
                "book_name": mb["book_name"],
            }
        )
    moves_out.sort(key=lambda m: (-m["games"], -m["score_pct"]))

    # ECO book continuations not yet played
    book_continuations: list[dict[str, Any]] = []
    if opening_book is not None:
        for edge in opening_book.lookup_book_continuations(pos_key):
            if edge["move_uci"] not in played_ucis:
                book_continuations.append(edge)

    pos_book = opening_book.lookup_position_key(pos_key) if opening_book else None
    total_persp = total_pw + total_pd + total_pl
    summary_score = (
        round(100.0 * (total_pw + 0.5 * total_pd) / total_persp, 1)
        if total_persp
        else 0.0
    )

    return {
        "position_key": pos_key,
        "fen": full_fen,
        "turn": turn,
        "eco": pos_book[0] if pos_book else None,
        "opening_name": pos_book[1] if pos_book else None,
        "using_all_sides": using_all_sides,
        "perspective": norm_persp,
        "pov_label": pov_for_summary,
        "summary": {
            "games": len(seen_games),
            "white_wins": total_w,
            "draws": total_d,
            "black_wins": total_b,
            "perspective_wins": total_pw,
            "perspective_draws": total_pd,
            "perspective_losses": total_pl,
            "score_pct": summary_score,
            "avg_opp_elo": round(sum(opp_elos) / len(opp_elos)) if opp_elos else None,
            "analyzed_games": len(analyzed_games),
            "avg_eval_cp": round(sum(evals_white) / len(evals_white)) if evals_white else None,
        },
        "moves": moves_out,
        "book_continuations": book_continuations[:12],
        "games": matching_games,
    }


def query_subtree(
    *,
    position_key: str | None = None,
    fen: str | None = None,
    max_depth: int = 4,
    min_games: int = 2,
    max_nodes: int = 400,
    player: str | None = None,
    perspective: str = "both",
    environment: str | None = None,
    time_class: str | None = None,
    date_from: str | None = None,
    date_to: str | None = None,
    min_opp_elo: int | None = None,
    max_opp_elo: int | None = None,
) -> dict[str, Any]:
    root_key, root_fen, root_turn = _normalize_position(position_key, fen)
    depth_cap = max(1, min(8, int(max_depth)))
    min_g = max(1, int(min_games))
    node_cap = max(1, min(1000, int(max_nodes)))

    players = _resolve_players(player)
    norm_persp = perspective if perspective in ("white", "black") else "both"
    where_sql, where_params = _build_game_filters(
        players=players,
        perspective=norm_persp,
        environment=environment,
        time_class=time_class,
        date_from=date_from,
        date_to=date_to,
        min_opp_elo=min_opp_elo,
        max_opp_elo=max_opp_elo,
    )

    # Frontier BFS querying only positions reachable from root_key (uses idx_ot_pos)
    adj: dict[str, dict[str, dict[str, Any]]] = defaultdict(dict)
    queried_positions: set[str] = set()
    frontier: set[str] = {root_key}

    with get_conn() as conn:
        for _level in range(depth_cap):
            batch_keys = [k for k in frontier if k not in queried_positions]
            if not batch_keys:
                break
            queried_positions.update(batch_keys)
            next_frontier: set[str] = set()
            for i in range(0, len(batch_keys), 400):
                chunk = batch_keys[i : i + 400]
                ph = ",".join("?" for _ in chunk)
                sql = f"""
                    SELECT
                        ot.game_id, ot.position_key, ot.next_position_key, ot.move_uci, ot.move_san, ot.side,
                        g.white, g.black, g.result, p.eval_cp
                    FROM opening_transitions ot
                    JOIN games g ON g.id = ot.game_id
                    LEFT JOIN plies p ON p.game_id = ot.game_id AND p.ply = ot.ply
                    WHERE ot.position_key IN ({ph}) AND {where_sql}
                """
                rows = conn.execute(sql, [*chunk, *where_params]).fetchall()
                for r in rows:
                    pk = r["position_key"]
                    uci = r["move_uci"]
                    gid = r["game_id"]
                    edge = adj[pk].get(uci)
                    if edge is None:
                        edge = {
                            "move_uci": uci,
                            "move_san": r["move_san"],
                            "next_position_key": r["next_position_key"],
                            "side": r["side"],
                            "games": 0,
                            "wins": 0,
                            "draws": 0,
                            "losses": 0,
                            "evals_white": [],
                            "seen_games": set(),
                        }
                        adj[pk][uci] = edge
                    if gid in edge["seen_games"]:
                        continue
                    edge["seen_games"].add(gid)
                    edge["games"] += 1
                    side_pov = _game_side_for_perspective(r, players, norm_persp)
                    res = r["result"]
                    if res == "1/2-1/2":
                        edge["draws"] += 1
                    elif (side_pov == "white" and res == "1-0") or (side_pov == "black" and res == "0-1"):
                        edge["wins"] += 1
                    elif (side_pov == "white" and res == "0-1") or (side_pov == "black" and res == "1-0"):
                        edge["losses"] += 1
                    if r["eval_cp"] is not None:
                        edge["evals_white"].append(int(r["eval_cp"]))

            for pk in batch_keys:
                for edge in adj.get(pk, {}).values():
                    if edge["games"] >= min_g and edge["next_position_key"] not in queried_positions:
                        next_frontier.add(edge["next_position_key"])
            frontier = next_frontier

    node_count = 0
    pov_sign = -1 if norm_persp == "black" else 1

    def build_children(pos_key: str, ply_offset: int, path_visited: set[str]) -> list[dict[str, Any]]:
        nonlocal node_count
        if ply_offset > depth_cap or node_count >= node_cap:
            return []
        edges = adj.get(pos_key)
        if not edges:
            return []
        total_parent = sum(e["games"] for e in edges.values())
        children: list[dict[str, Any]] = []
        sorted_edges = sorted(edges.values(), key=lambda e: -e["games"])
        for e in sorted_edges:
            if e["games"] < min_g or node_count >= node_cap:
                continue
            nxt = e["next_position_key"]
            if nxt in path_visited:
                continue
            node_count += 1
            tot_wdl = e["wins"] + e["draws"] + e["losses"]
            score_pct = round(100.0 * (e["wins"] + 0.5 * e["draws"]) / tot_wdl, 1) if tot_wdl else 0.0
            avg_ev = (
                round(sum(e["evals_white"]) / len(e["evals_white"]))
                if e["evals_white"]
                else None
            )
            avg_ev_user = (avg_ev * pov_sign) if avg_ev is not None else None
            is_problem = e["games"] >= 3 and (
                score_pct < 42.0 or (avg_ev_user is not None and avg_ev_user <= -80)
            )
            next_visited = path_visited | {nxt}
            sub_children = build_children(nxt, ply_offset + 1, next_visited)
            children.append(
                {
                    "move_san": e["move_san"],
                    "move_uci": e["move_uci"],
                    "position_key": nxt,
                    "ply_offset": ply_offset,
                    "side": e["side"],
                    "games": e["games"],
                    "share_pct": round(100.0 * e["games"] / max(1, total_parent), 1),
                    "wins": e["wins"],
                    "draws": e["draws"],
                    "losses": e["losses"],
                    "score_pct": score_pct,
                    "avg_eval_cp": avg_ev,
                    "is_problem_line": is_problem,
                    "children": sub_children,
                }
            )
        return children

    tree_children = build_children(root_key, 1, {root_key})
    return {
        "position_key": root_key,
        "fen": root_fen,
        "turn": root_turn,
        "max_depth": depth_cap,
        "min_games": min_g,
        "node_count": node_count,
        "children": tree_children,
    }


async def fetch_lichess_masters(
    fen: str, *, client: httpx.AsyncClient | None = None
) -> dict[str, Any]:
    """Opt-in proxy to Lichess Masters Explorer API with 500-entry LRU cache."""
    settings = get_settings()
    if not settings.get("use_lichess_explorer"):
        return {"enabled": False, "available": False, "moves": [], "white": 0, "draws": 0, "black": 0}

    pos_key, full_fen, _ = _normalize_position(None, fen)
    if pos_key in _MASTERS_CACHE:
        _MASTERS_CACHE.move_to_end(pos_key)
        return _MASTERS_CACHE[pos_key]

    owns = client is None
    if owns:
        client = httpx.AsyncClient(headers={"User-Agent": "ChessReviewLocal/1.0"}, timeout=8.0)
    assert client is not None
    try:
        resp = await client.get(
            "https://explorer.lichess.ovh/masters",
            params={"fen": full_fen, "moves": 10},
        )
        resp.raise_for_status()
        raw = resp.json()
        out = {
            "enabled": True,
            "available": True,
            "white": int(raw.get("white") or 0),
            "draws": int(raw.get("draws") or 0),
            "black": int(raw.get("black") or 0),
            "opening": raw.get("opening"),
            "moves": [
                {
                    "uci": m.get("uci"),
                    "san": m.get("san"),
                    "white": int(m.get("white") or 0),
                    "draws": int(m.get("draws") or 0),
                    "black": int(m.get("black") or 0),
                    "averageRating": m.get("averageRating"),
                }
                for m in (raw.get("moves") or [])
            ],
        }
        _MASTERS_CACHE[pos_key] = out
        if len(_MASTERS_CACHE) > _MASTERS_CACHE_MAX:
            _MASTERS_CACHE.popitem(last=False)
        return out
    except Exception:
        return {
            "enabled": True,
            "available": False,
            "moves": [],
            "white": 0,
            "draws": 0,
            "black": 0,
        }
    finally:
        if owns:
            await client.aclose()
