"""SM-2 Spaced Repetition, Opening Studies, Endgame Studies, and interactive play-out."""

from __future__ import annotations

import json
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from typing import Any

import chess

from .db import get_conn, get_settings
from .endgames import ENDGAME_LABELS, classify_endgame
from .engine import EngineManager
from .metrics import mover_win_pct
from .tablebase import probe_tablebase


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _is_due(next_review_at: str | None, solved: bool) -> bool:
    if not next_review_at:
        return True
    try:
        dt = datetime.fromisoformat(next_review_at.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt <= _utc_now()
    except ValueError:
        return not solved


def compute_sm2_update(
    *,
    ease_factor: float = 2.5,
    interval_days: float = 0.0,
    repetitions: int = 0,
    lapses: int = 0,
    outcome: str = "clean",
    now: datetime | None = None,
) -> dict[str, Any]:
    """Compute next SM-2 scheduling state for outcome in ('clean', 'retry', 'fail')."""
    ef = max(1.3, min(3.0, float(ease_factor or 2.5)))
    iv = max(0.0, float(interval_days or 0.0))
    reps = max(0, int(repetitions or 0))
    laps = max(0, int(lapses or 0))
    ts = now or _utc_now()

    if outcome == "clean":
        reps += 1
        if reps == 1:
            iv = 1.0
        elif reps == 2:
            iv = 3.0
        else:
            iv = round(max(1.0, iv) * ef, 2)
        ef = min(3.0, round(ef + 0.1, 2))
        solved = 1
    elif outcome == "retry":
        iv = round(max(1.0, iv * 0.8), 2)
        ef = max(1.3, round(ef - 0.1, 2))
        solved = 1
    else:  # fail / revealed hint
        reps = 0
        laps += 1
        iv = 0.5
        ef = max(1.3, round(ef - 0.2, 2))
        solved = 0

    next_review = (ts + timedelta(days=iv)).isoformat()
    return {
        "solved": solved,
        "ease_factor": ef,
        "interval_days": iv,
        "repetitions": reps,
        "lapses": laps,
        "last_attempted_at": ts.isoformat(),
        "next_review_at": next_review,
    }


def record_study_review(
    *,
    game_id: str,
    ply: int,
    outcome: str,
    card_type: str = "tactic",
    position_key: str | None = None,
) -> dict[str, Any]:
    norm_outcome = outcome if outcome in ("clean", "retry", "fail") else "fail"
    with get_conn() as conn:
        existing = conn.execute(
            "SELECT * FROM puzzle_progress WHERE game_id = ? AND ply = ?",
            (game_id, ply),
        ).fetchone()
        prior = existing
        if prior is None and card_type == "opening" and position_key:
            prior = conn.execute(
                "SELECT * FROM puzzle_progress WHERE card_type = 'opening' AND position_key = ? "
                "ORDER BY COALESCE(last_attempted_at, '') DESC LIMIT 1",
                (position_key,),
            ).fetchone()
        if prior is not None:
            upd = compute_sm2_update(
                ease_factor=prior["ease_factor"],
                interval_days=prior["interval_days"],
                repetitions=prior["repetitions"],
                lapses=prior["lapses"],
                outcome=norm_outcome,
            )
            attempts = int(prior["attempts"]) + 1
            solved_val = max(int(prior["solved"]), upd["solved"]) if norm_outcome != "fail" else upd["solved"]
        else:
            upd = compute_sm2_update(outcome=norm_outcome)
            attempts = 1
            solved_val = upd["solved"]

        if existing is not None:
            conn.execute(
                """
                UPDATE puzzle_progress SET
                    solved = ?, attempts = ?, card_type = ?, position_key = COALESCE(?, position_key),
                    ease_factor = ?, interval_days = ?, repetitions = ?, lapses = ?,
                    last_attempted_at = ?, next_review_at = ?
                WHERE game_id = ? AND ply = ?
                """,
                (
                    solved_val,
                    attempts,
                    card_type,
                    position_key,
                    upd["ease_factor"],
                    upd["interval_days"],
                    upd["repetitions"],
                    upd["lapses"],
                    upd["last_attempted_at"],
                    upd["next_review_at"],
                    game_id,
                    ply,
                ),
            )
        else:
            conn.execute(
                """
                INSERT INTO puzzle_progress (
                    game_id, ply, solved, attempts, last_attempted_at,
                    card_type, position_key, ease_factor, interval_days,
                    repetitions, lapses, next_review_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    game_id,
                    ply,
                    solved_val,
                    attempts,
                    upd["last_attempted_at"],
                    card_type,
                    position_key,
                    upd["ease_factor"],
                    upd["interval_days"],
                    upd["repetitions"],
                    upd["lapses"],
                    upd["next_review_at"],
                ),
            )

        if card_type == "opening" and position_key:
            conn.execute(
                """
                UPDATE puzzle_progress SET
                    solved = ?, attempts = ?,
                    ease_factor = ?, interval_days = ?, repetitions = ?, lapses = ?,
                    last_attempted_at = ?, next_review_at = ?
                WHERE card_type = 'opening' AND position_key = ?
                """,
                (
                    solved_val,
                    attempts,
                    upd["ease_factor"],
                    upd["interval_days"],
                    upd["repetitions"],
                    upd["lapses"],
                    upd["last_attempted_at"],
                    upd["next_review_at"],
                    position_key,
                ),
            )
    return {
        "game_id": game_id,
        "ply": ply,
        "card_type": card_type,
        "solved": bool(solved_val),
        "attempts": attempts,
        "ease_factor": upd["ease_factor"],
        "interval_days": upd["interval_days"],
        "repetitions": upd["repetitions"],
        "lapses": upd["lapses"],
        "next_review_at": upd["next_review_at"],
    }


def _build_opening_line(
    fen_before: str,
    best_move_uci: str,
    pv_json_before: str | None,
    opp_reply_lookup: dict[str, str],
) -> list[dict[str, Any]]:
    """Build a 3-5 ply training line: user move -> most-common opp reply (or PV) -> user move."""
    steps: list[dict[str, Any]] = []
    try:
        board = chess.Board(fen_before)
    except ValueError:
        return steps

    all_lines: list[list[str]] = []
    pv_ucis: list[str] = []
    if pv_json_before:
        try:
            parsed_lines = json.loads(pv_json_before)
            if isinstance(parsed_lines, list):
                for ln in parsed_lines:
                    if isinstance(ln, dict) and ln.get("uci_line"):
                        all_lines.append(list(ln["uci_line"]))
                if all_lines:
                    pv_ucis = list(all_lines[0])
        except (TypeError, json.JSONDecodeError):
            pass

    if not pv_ucis and best_move_uci:
        pv_ucis = [best_move_uci]
    elif pv_ucis and best_move_uci and pv_ucis[0] != best_move_uci:
        alt_first = next((ln for ln in all_lines if ln and ln[0] == best_move_uci), None)
        pv_ucis = list(alt_first) if alt_first else [best_move_uci]

    for i in range(5):
        is_user_step = (i % 2 == 0)
        chosen_uci: str | None = None
        if not is_user_step:
            # Prefer most common opponent response from personal opening_transitions (>= 2 games)
            common = opp_reply_lookup.get(board.epd())
            if common:
                try:
                    mv_c = chess.Move.from_uci(common)
                    if mv_c in board.legal_moves:
                        chosen_uci = common
                except ValueError:
                    pass
            if chosen_uci is not None:
                pv_matches = i < len(pv_ucis) and chosen_uci == pv_ucis[i]
                if not pv_matches:
                    prefix = [s["uci"] for s in steps] + [chosen_uci]
                    matched_line = next(
                        (ln for ln in all_lines if len(ln) >= len(prefix) and ln[: len(prefix)] == prefix),
                        None,
                    )
                    if matched_line is not None:
                        pv_ucis = list(matched_line)
                    else:
                        break
        if chosen_uci is None and i < len(pv_ucis):
            try:
                mv_p = chess.Move.from_uci(pv_ucis[i])
                if mv_p in board.legal_moves:
                    chosen_uci = pv_ucis[i]
            except ValueError:
                pass
        if not chosen_uci:
            break
        mv = chess.Move.from_uci(chosen_uci)
        san = board.san(mv)
        fen_at = board.fen()
        board.push(mv)
        steps.append(
            {
                "step": i,
                "role": "user" if is_user_step else "opponent",
                "uci": chosen_uci,
                "san": san,
                "fen_before": fen_at,
                "fen_after": board.fen(),
            }
        )
    # Trim trailing opponent move so drill ends on a user move
    if steps and steps[-1]["role"] == "opponent":
        steps.pop()
    return steps


def get_studies(
    *,
    player: str | None = None,
    color: str | None = None,
    environment: str | None = None,
    time_class: str | None = None,
    due_only: bool = False,
) -> dict[str, Any]:
    settings = get_settings()
    my_usernames = [u.strip().lower() for u in (settings.get("my_usernames") or []) if u and u.strip()]
    target_lower = player.strip().lower() if player and player.strip() else None

    clauses = ["status = 'completed'"]
    params: list[Any] = []
    if environment and environment in ("online", "otb"):
        clauses.append("environment = ?")
        params.append(environment)
    if time_class and time_class != "all":
        clauses.append("time_class = ?")
        params.append(time_class)

    with get_conn() as conn:
        game_rows = conn.execute(
            f"SELECT id, white, black, result, date, played_at, eco, opening_name, "
            f"book_end_ply, endgame_start_ply, endgame_type, environment, time_class "
            f"FROM games WHERE {' AND '.join(clauses)} "
            f"ORDER BY COALESCE(played_at, REPLACE(date, '.', '-'), created_at) DESC",
            params,
        ).fetchall()

        progress_rows = conn.execute("SELECT * FROM puzzle_progress").fetchall()
        prog_map = {(r["game_id"], r["ply"]): dict(r) for r in progress_rows}
        opening_prog_by_pos: dict[str, dict[str, Any]] = {}
        for r in progress_rows:
            if r["card_type"] == "opening" and r["position_key"]:
                pk = r["position_key"]
                prev_r = opening_prog_by_pos.get(pk)
                if prev_r is None or (r["last_attempted_at"] or "") >= (prev_r.get("last_attempted_at") or ""):
                    opening_prog_by_pos[pk] = dict(r)

    perspectives: list[tuple[Any, str]] = []
    for g in game_rows:
        w = (g["white"] or "").lower()
        b = (g["black"] or "").lower()
        sides: list[str] = []
        if target_lower:
            if w == target_lower:
                sides.append("white")
            if b == target_lower:
                sides.append("black")
        elif my_usernames:
            if w in my_usernames:
                sides.append("white")
            if b in my_usernames:
                sides.append("black")
        else:
            sides = ["white", "black"]
        for s in sides:
            if color in ("white", "black") and s != color:
                continue
            perspectives.append((g, s))

    if not perspectives:
        return {
            "summary": {"total": 0, "due": 0, "solved": 0, "mastery_pct": 0.0},
            "opening_studies": [],
            "endgame_studies": [],
            "tactic_drills": [],
        }

    game_ids = list({g["id"] for g, _ in perspectives})
    plies_by_game: dict[str, dict[int, Any]] = defaultdict(dict)
    ot_move_games: dict[str, dict[str, set[str]]] = defaultdict(lambda: defaultdict(set))
    reach_games: dict[str, set[str]] = defaultdict(set)
    with get_conn() as conn:
        for i in range(0, len(game_ids), 500):
            chunk = game_ids[i : i + 500]
            ph = ",".join("?" for _ in chunk)
            rows = conn.execute(
                f"SELECT game_id, ply, move_number, side, uci, san, fen, eval_cp, mate_in, "
                f"win_pct_white, best_move_uci, best_move_san, pv_json, win_drop, "
                f"phase, classification, comment "
                f"FROM plies WHERE game_id IN ({ph}) ORDER BY game_id, ply",
                chunk,
            ).fetchall()
            for p in rows:
                plies_by_game[p["game_id"]][p["ply"]] = p

            ot_rows = conn.execute(
                f"SELECT game_id, position_key, move_uci FROM opening_transitions "
                f"WHERE game_id IN ({ph})",
                chunk,
            ).fetchall()
            for ot in ot_rows:
                pk = ot["position_key"]
                gid_ot = ot["game_id"]
                reach_games[pk].add(gid_ot)
                ot_move_games[pk][ot["move_uci"]].add(gid_ot)

    opp_reply_lookup: dict[str, str] = {}
    for pk, mv_map in ot_move_games.items():
        ranked = sorted(
            ((len(gids), uci) for uci, gids in mv_map.items() if len(gids) >= 2),
            key=lambda x: (-x[0], x[1]),
        )
        if ranked:
            opp_reply_lookup[pk] = ranked[0][1]
    reach_map: dict[str, int] = {pk: len(gids) for pk, gids in reach_games.items()}

    opening_clusters: dict[str, dict[str, Any]] = {}
    endgame_studies: list[dict[str, Any]] = []
    tactic_drills: list[dict[str, Any]] = []

    def _format_sm2(pr: dict[str, Any] | None) -> dict[str, Any]:
        if not pr:
            return {
                "solved": False,
                "attempts": 0,
                "ease_factor": 2.5,
                "interval_days": 0.0,
                "repetitions": 0,
                "lapses": 0,
                "next_review_at": None,
                "is_due": True,
            }
        solved = bool(pr.get("solved"))
        return {
            "solved": solved,
            "attempts": int(pr.get("attempts") or 0),
            "ease_factor": float(pr.get("ease_factor") or 2.5),
            "interval_days": float(pr.get("interval_days") or 0.0),
            "repetitions": int(pr.get("repetitions") or 0),
            "lapses": int(pr.get("lapses") or 0),
            "next_review_at": pr.get("next_review_at"),
            "is_due": _is_due(pr.get("next_review_at"), solved),
        }

    def _sm2_fields(gid: str, ply: int) -> dict[str, Any]:
        return _format_sm2(prog_map.get((gid, ply)))

    def _sm2_fields_for_opening(pos_key: str, gid: str, ply: int) -> dict[str, Any]:
        return _format_sm2(opening_prog_by_pos.get(pos_key) or prog_map.get((gid, ply)))

    for g, side in perspectives:
        gid = g["id"]
        g_plies = plies_by_game.get(gid, {})
        book_end = int(g["book_end_ply"] or 0)
        outcome = (
            "win" if (side == "white" and g["result"] == "1-0") or (side == "black" and g["result"] == "0-1")
            else "loss" if (side == "white" and g["result"] == "0-1") or (side == "black" and g["result"] == "1-0")
            else "draw"
        )
        opponent = g["black"] if side == "white" else g["white"]

        for ply_idx, p in g_plies.items():
            if ply_idx == 0 or p["side"] != side:
                continue
            prev = g_plies.get(ply_idx - 1)
            if prev is None or not p["best_move_uci"] or p["uci"] == p["best_move_uci"]:
                continue
            cls = p["classification"] or ""
            win_drop = float(p["win_drop"] or 0.0)
            phase = p["phase"] or "middlegame"
            win_before = (
                mover_win_pct(prev["win_pct_white"], side)
                if prev["win_pct_white"] is not None
                else 50.0
            )

            # 1) Opening Study clustering
            if (
                (phase == "opening" or ply_idx <= book_end + 10)
                and cls in ("inaccuracy", "miss", "mistake", "blunder")
                and win_drop >= 6.0
            ):
                try:
                    pos_key = chess.Board(prev["fen"]).epd()
                except ValueError:
                    continue
                cluster = opening_clusters.get(pos_key)
                if cluster is None:
                    cluster = {
                        "position_key": pos_key,
                        "game_id": gid,
                        "ply": ply_idx,
                        "move_number": p["move_number"],
                        "side": side,
                        "fen_before": prev["fen"],
                        "best_uci": p["best_move_uci"],
                        "best_san": p["best_move_san"],
                        "pv_json_before": prev["pv_json"],
                        "comment": p["comment"],
                        "eco": g["eco"] or "—",
                        "opening_name": g["opening_name"] or "Unknown Opening",
                        "occurrences": 0,
                        "wins": 0,
                        "draws": 0,
                        "losses": 0,
                        "win_drops": [],
                        "played_sans": Counter(),
                        "game_ids": set(),
                    }
                    opening_clusters[pos_key] = cluster
                cluster["occurrences"] += 1
                cluster["win_drops"].append(win_drop)
                cluster["played_sans"][p["san"]] += 1
                if gid not in cluster["game_ids"]:
                    cluster["game_ids"].add(gid)
                    if outcome == "win":
                        cluster["wins"] += 1
                    elif outcome == "draw":
                        cluster["draws"] += 1
                    else:
                        cluster["losses"] += 1
                continue

            # 2) Endgame Studies
            if (
                phase == "endgame"
                and cls in ("miss", "mistake", "blunder")
                and win_drop >= 10.0
            ):
                eg_type = g["endgame_type"]
                if not eg_type:
                    try:
                        eg_type = classify_endgame(chess.Board(prev["fen"]))
                    except ValueError:
                        eg_type = "other"
                objective = "convert" if win_before >= 68.0 else "defend"
                sm2 = _sm2_fields(gid, ply_idx)
                endgame_studies.append(
                    {
                        "game_id": gid,
                        "ply": ply_idx,
                        "move_number": p["move_number"],
                        "side": side,
                        "fen_before": prev["fen"],
                        "played_uci": p["uci"],
                        "played_san": p["san"],
                        "best_uci": p["best_move_uci"],
                        "best_san": p["best_move_san"],
                        "win_before": round(win_before, 1),
                        "win_drop": round(win_drop, 1),
                        "classification": cls,
                        "comment": p["comment"],
                        "endgame_type": eg_type,
                        "endgame_label": ENDGAME_LABELS.get(eg_type, eg_type),
                        "objective": objective,
                        "opponent": opponent,
                        "date": (g["played_at"] or g["date"] or "")[:10],
                        "card_type": "endgame",
                        **sm2,
                    }
                )
                continue

            # 3) Tactical / Middlegame Blunder Drills
            if cls in ("mistake", "miss", "blunder") and win_drop >= 10.0:
                sm2 = _sm2_fields(gid, ply_idx)
                tactic_drills.append(
                    {
                        "game_id": gid,
                        "ply": ply_idx,
                        "move_number": p["move_number"],
                        "side": side,
                        "fen_before": prev["fen"],
                        "played_uci": p["uci"],
                        "played_san": p["san"],
                        "best_uci": p["best_move_uci"],
                        "best_san": p["best_move_san"],
                        "win_drop": round(win_drop, 1),
                        "classification": cls,
                        "comment": p["comment"],
                        "opening_name": g["opening_name"] or "Unknown Opening",
                        "date": (g["played_at"] or g["date"] or "")[:10],
                        "opponent": opponent,
                        "card_type": "tactic",
                        **sm2,
                    }
                )

    opening_studies: list[dict[str, Any]] = []
    for cl in opening_clusters.values():
        avg_drop = sum(cl["win_drops"]) / len(cl["win_drops"])
        reach = reach_map.get(cl["position_key"], len(cl["game_ids"]))
        reach_bonus = min(15.0, max(0, reach - 1) * 2.5)
        impact = round(cl["occurrences"] * avg_drop + reach_bonus, 1)
        common_san, common_cnt = cl["played_sans"].most_common(1)[0]
        n_games = len(cl["game_ids"])
        context = (
            f"Reached in {reach} game{'' if reach == 1 else 's'} "
            f"(mistake in {n_games}: won {cl['wins']}, drew {cl['draws']}, lost {cl['losses']}). "
            f"You played {common_san} {common_cnt} time{'' if common_cnt == 1 else 's'} "
            f"(-{avg_drop:.1f}% avg win drop)."
        )
        line = _build_opening_line(
            cl["fen_before"], cl["best_uci"], cl["pv_json_before"], opp_reply_lookup
        )
        sm2 = _sm2_fields_for_opening(cl["position_key"], cl["game_id"], cl["ply"])
        opening_studies.append(
            {
                "game_id": cl["game_id"],
                "ply": cl["ply"],
                "position_key": cl["position_key"],
                "move_number": cl["move_number"],
                "side": cl["side"],
                "fen_before": cl["fen_before"],
                "best_uci": cl["best_uci"],
                "best_san": cl["best_san"],
                "common_mistake_san": common_san,
                "occurrences": cl["occurrences"],
                "games_reached": n_games,
                "wins": cl["wins"],
                "draws": cl["draws"],
                "losses": cl["losses"],
                "avg_win_drop": round(avg_drop, 1),
                "impact_score": impact,
                "eco": cl["eco"],
                "opening_name": cl["opening_name"],
                "context": context,
                "comment": cl["comment"],
                "training_line": line,
                "card_type": "opening",
                **sm2,
            }
        )

    opening_studies.sort(key=lambda s: (not s["is_due"], -s["impact_score"]))
    endgame_studies.sort(key=lambda s: (not s["is_due"], -s["win_drop"]))
    tactic_drills.sort(key=lambda s: (not s["is_due"], -s["win_drop"]))

    all_cards = opening_studies + endgame_studies + tactic_drills
    total_cards = len(all_cards)
    due_cards = sum(1 for c in all_cards if c["is_due"])
    solved_cards = sum(1 for c in all_cards if c["solved"])
    mastery_pct = round(100.0 * solved_cards / total_cards, 1) if total_cards else 0.0

    if due_only:
        opening_studies = [c for c in opening_studies if c["is_due"]]
        endgame_studies = [c for c in endgame_studies if c["is_due"]]
        tactic_drills = [c for c in tactic_drills if c["is_due"]]

    return {
        "summary": {
            "total": total_cards,
            "due": due_cards,
            "solved": solved_cards,
            "mastery_pct": mastery_pct,
        },
        "opening_studies": opening_studies[:60],
        "endgame_studies": endgame_studies[:60],
        "tactic_drills": tactic_drills[:80],
    }


async def evaluate_endgame_step(
    *,
    fen: str,
    user_uci: str,
    objective: str,
    difficulty: str,
    engine_manager: EngineManager,
    settings: dict[str, Any],
    moves_played: int = 0,
) -> dict[str, Any]:
    """Evaluate a user's endgame study move and reply with Stockfish (plus optional tablebase)."""
    board = chess.Board(fen)
    if not board.is_valid():
        raise ValueError("Invalid chess position (board state is not legal).")
    move = chess.Move.from_uci(user_uci)
    if move not in board.legal_moves:
        raise ValueError(f"Illegal move {user_uci}")

    user_side = "white" if board.turn == chess.WHITE else "black"
    user_san = board.san(move)

    syzygy_path = str(settings.get("syzygy_path") or "")
    use_tb = bool(settings.get("use_lichess_tablebase"))

    tb_before = await probe_tablebase(fen, syzygy_path, use_tb)
    ev = await engine_manager.evaluate_single_move(fen, user_uci, depth=14)
    win_drop = float(ev["win_drop"])
    win_after_user = mover_win_pct(float(ev["win_pct_white"]), user_side)

    after_user = board.copy(stack=False)
    after_user.push(move)
    tb_after_user = await probe_tablebase(after_user.fen(), syzygy_path, use_tb)

    # Objective preservation check
    verdict = "ok"
    reason = ""
    if tb_before["available"] and tb_after_user["available"]:
        # Opponent WDL after user's move is inverted relative to user
        opp_cat = tb_after_user["category"]
        user_cat_after = "win" if opp_cat == "loss" else "loss" if opp_cat == "win" else "draw"
        if tb_before["category"] == "win" and user_cat_after != "win":
            verdict = "mistake"
            reason = f"Tablebase: {user_san} degrades a theoretical win to a {user_cat_after}."
        elif tb_before["category"] == "draw" and user_cat_after == "loss":
            verdict = "mistake"
            reason = f"Tablebase: {user_san} throws away the draw into a theoretical loss."
    else:
        if objective == "convert":
            if win_drop > 4.5 or win_after_user < 62.0:
                verdict = "mistake"
                reason = f"{user_san} drops {win_drop:.1f}% win chances. Best was {ev['best_san']}."
        else:  # defend
            if win_drop > 4.5 or win_after_user < 35.0:
                verdict = "mistake"
                reason = f"{user_san} slips by {win_drop:.1f}%. Best defense was {ev['best_san']}."

    if verdict == "mistake":
        return {
            "verdict": "mistake",
            "user_san": user_san,
            "user_uci": user_uci,
            "best_uci": tb_before["best_move_uci"] or ev["best_uci"],
            "best_san": tb_before["best_move_san"] or ev["best_san"],
            "win_drop": round(win_drop, 1),
            "reason": reason,
            "fen_after_user": after_user.fen(),
            "reply_uci": None,
            "reply_san": None,
            "fen_after_reply": None,
            "eval_cp": ev["eval_cp"],
            "mate_in": ev["mate_in"],
            "win_pct_white": ev["win_pct_white"],
            "game_over": False,
            "study_complete": False,
            "tablebase": tb_after_user,
        }

    # Check if user ended the game (checkmate/stalemate/insufficient material/claimable draw)
    if after_user.is_game_over(claim_draw=True):
        return {
            "verdict": "ok",
            "user_san": user_san,
            "user_uci": user_uci,
            "best_uci": ev["best_uci"],
            "best_san": ev["best_san"],
            "win_drop": round(win_drop, 1),
            "reason": "Checkmate!" if after_user.is_checkmate() else "Draw reached.",
            "fen_after_user": after_user.fen(),
            "reply_uci": None,
            "reply_san": None,
            "fen_after_reply": after_user.fen(),
            "eval_cp": ev["eval_cp"],
            "mate_in": ev["mate_in"],
            "win_pct_white": ev["win_pct_white"],
            "game_over": True,
            "study_complete": True,
            "tablebase": tb_after_user,
        }

    # Compute opponent reply using isolated _explorer_engine with timeout & auto-recovery
    diff_depth = {"club": 10, "strong": 14, "max": 18}.get(difficulty, 14)
    info = await engine_manager.best_move_reply(after_user, depth=diff_depth, time_limit=0.7)
    pv = info.get("pv") or []
    reply_move = pv[0] if pv else next(iter(after_user.legal_moves))
    reply_san = after_user.san(reply_move)
    reply_uci = reply_move.uci()
    after_reply = after_user.copy(stack=False)
    after_reply.push(reply_move)

    from .metrics import score_to_win_pct

    reply_game_over = after_reply.is_game_over(claim_draw=True)
    if after_reply.is_checkmate():
        winner_is_white = after_user.turn == chess.WHITE
        rep_mate = 0
        rep_cp = 10000 if winner_is_white else -10000
        rep_win_w = 100.0 if winner_is_white else 0.0
    elif reply_game_over:
        rep_mate = None
        rep_cp = 0
        rep_win_w = 50.0
    else:
        score_w = info.get("score").white() if info.get("score") else None
        rep_mate = score_w.mate() if score_w else None
        rep_cp = (10000 if rep_mate > 0 else -10000) if rep_mate is not None else (score_w.score() if score_w else 0)
        rep_win_w = score_to_win_pct(rep_cp, rep_mate)
    tb_reply = await probe_tablebase(after_reply.fen(), syzygy_path, use_tb)

    step_num = int(moves_played) + 1
    study_complete = reply_game_over
    if after_reply.is_checkmate():
        reason = "Checkmate on the board."
    elif reply_game_over:
        reason = "Draw reached."
    else:
        user_win_after_reply = mover_win_pct(rep_win_w, user_side)
        if objective == "defend" and step_num >= 6 and user_win_after_reply >= 35.0:
            study_complete = True
            reason = f"Great defense! Held for {step_num} moves ({user_win_after_reply:.0f}% chances)."
        elif objective == "convert" and step_num >= 6 and user_win_after_reply >= 88.0:
            study_complete = True
            reason = f"Clean conversion! Completely winning after {step_num} moves ({user_win_after_reply:.0f}%)."
        else:
            reason = f"Good move ({user_san}). Opponent replies {reply_san}."

    return {
        "verdict": "ok",
        "user_san": user_san,
        "user_uci": user_uci,
        "best_uci": ev["best_uci"],
        "best_san": ev["best_san"],
        "win_drop": round(win_drop, 1),
        "reason": reason,
        "fen_after_user": after_user.fen(),
        "reply_uci": reply_uci,
        "reply_san": reply_san,
        "fen_after_reply": after_reply.fen(),
        "eval_cp": rep_cp,
        "mate_in": rep_mate,
        "win_pct_white": round(rep_win_w, 2),
        "game_over": reply_game_over,
        "study_complete": study_complete,
        "tablebase": tb_reply,
    }
