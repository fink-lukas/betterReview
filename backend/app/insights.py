"""Cross-game Insights, Weak-Point Diagnostics, Opening Leaks, Time Analysis & Blunder Drills."""

from __future__ import annotations

import json
from collections import defaultdict
from typing import Any

from .db import get_conn, get_settings
from .endgames import ENDGAME_LABELS
from .metrics import aggregate_accuracy, mover_win_pct
from .rating import estimate_calibrated_fide, estimate_phase_fide

CLS_KEYS = ("brilliant", "great", "best", "excellent", "good", "inaccuracy", "miss", "mistake", "blunder")

CLOCK_BUCKETS = [
    ("<30s", 0.0, 30.0),
    ("30s–1m", 30.0, 60.0),
    ("1–2m", 60.0, 120.0),
    ("2–5m", 120.0, 300.0),
    (">5m", 300.0, 1e9),
]


def _game_outcome_for_side(result: str | None, side: str) -> str:
    if result == "1-0":
        return "win" if side == "white" else "loss"
    if result == "0-1":
        return "win" if side == "black" else "loss"
    if result == "1/2-1/2":
        return "draw"
    return "unknown"


def _list_available_players() -> list[str]:
    counts: dict[str, int] = defaultdict(int)
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT white, black FROM games WHERE status = 'completed'"
        ).fetchall()
    for r in rows:
        if r["white"]:
            counts[r["white"]] += 1
        if r["black"]:
            counts[r["black"]] += 1
    return [name for name, _ in sorted(counts.items(), key=lambda x: (-x[1], x[0].lower()))]


def compute_insights(
    player: str | None = None,
    color: str | None = None,
    time_class: str | None = None,
    environment: str | None = None,
    limit: int = 100,
) -> dict[str, Any]:
    settings = get_settings()
    my_usernames = [u.strip().lower() for u in (settings.get("my_usernames") or []) if u.strip()]
    available_players = _list_available_players()

    query = "SELECT * FROM games WHERE status = 'completed'"
    params: list[Any] = []
    if time_class and time_class != "all":
        query += " AND time_class = ?"
        params.append(time_class)
    if environment and environment in ("online", "otb"):
        query += " AND environment = ?"
        params.append(environment)
    query += " ORDER BY COALESCE(played_at, REPLACE(date, '.', '-'), created_at) ASC, created_at ASC"

    with get_conn() as conn:
        game_rows = conn.execute(query, params).fetchall()
        puzzle_rows = conn.execute(
            "SELECT game_id, ply, solved, attempts FROM puzzle_progress"
        ).fetchall()

    puzzle_map = {
        (r["game_id"], r["ply"]): {"solved": bool(r["solved"]), "attempts": int(r["attempts"])}
        for r in puzzle_rows
    }

    target_lower = player.strip().lower() if player and player.strip() else None
    using_all_sides = target_lower is None and not my_usernames

    # Determine list of (game_row, side) perspectives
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

    perspectives = perspectives[-max(1, limit) :]
    if not perspectives:
        return {
            "active_player": player,
            "using_all_sides": using_all_sides,
            "available_players": available_players,
            "games_analyzed": 0,
            "overview": None,
            "phases": {},
            "trends": [],
            "classifications": {},
            "weak_points": [],
            "openings": [],
            "clock_buckets": [],
            "impulsive": None,
            "conversion": None,
            "endgames": [],
            "blunder_drills": [],
        }

    game_ids = list({g["id"] for g, _ in perspectives})
    plies_by_game: dict[str, dict[int, Any]] = defaultdict(dict)
    ply_cols = (
        "game_id, ply, move_number, side, uci, san, fen, eval_cp, mate_in, "
        "win_pct_white, best_move_uci, best_move_san, pv_gap_win_pct, "
        "win_drop, cp_loss, accuracy, phase, classification, comment, "
        "clock_seconds, time_spent_seconds"
    )
    chunk_size = 500
    with get_conn() as conn:
        for i in range(0, len(game_ids), chunk_size):
            chunk = game_ids[i : i + chunk_size]
            placeholders = ",".join("?" for _ in chunk)
            rows = conn.execute(
                f"SELECT {ply_cols} FROM plies WHERE game_id IN ({placeholders}) ORDER BY game_id, ply",
                chunk,
            ).fetchall()
            for p in rows:
                plies_by_game[p["game_id"]][p["ply"]] = p

    wdl = {"win": 0, "draw": 0, "loss": 0, "unknown": 0}
    total_cls = {k: 0 for k in CLS_KEYS}
    total_non_book_moves = 0
    all_cp_losses: list[float] = []
    all_accs: list[float] = []
    all_wb: list[float] = []

    phase_accs: dict[str, list[float]] = {ph: [] for ph in ("opening", "middlegame", "endgame")}
    phase_wb: dict[str, list[float]] = {ph: [] for ph in ("opening", "middlegame", "endgame")}
    phase_cp: dict[str, list[float]] = {ph: [] for ph in ("opening", "middlegame", "endgame")}
    phase_blunders: dict[str, int] = {ph: 0 for ph in ("opening", "middlegame", "endgame")}
    phase_moves: dict[str, int] = {ph: 0 for ph in ("opening", "middlegame", "endgame")}

    fide_inputs: list[dict[str, Any]] = []
    trends: list[dict[str, Any]] = []
    opening_groups: dict[tuple[str, str, str], dict[str, Any]] = {}

    bucket_data: dict[str, dict[str, Any]] = {
        label: {"label": label, "moves": 0, "blunders": 0, "mistakes": 0, "accs": [], "wb": []}
        for label, _, _ in CLOCK_BUCKETS
    }
    impulsive_moves = {"moves": 0, "blunders": 0, "accs": [], "wb": []}
    thoughtful_moves = {"moves": 0, "blunders": 0, "accs": [], "wb": []}

    conv_stats = {
        "up2_games": 0,
        "up2_wins": 0,
        "up4_games": 0,
        "up4_wins": 0,
        "down2_games": 0,
        "down2_saved": 0,
    }

    blunder_drills: list[dict[str, Any]] = []
    sharp_losses: list[float] = []
    quiet_losses: list[float] = []
    endgame_groups: dict[str, dict[str, Any]] = {}

    for g, side in perspectives:
        gid = g["id"]
        summary = json.loads(g["summary_json"]) if g["summary_json"] else {}
        side_sum = summary.get(side, {})
        outcome = _game_outcome_for_side(g["result"], side)
        wdl[outcome] = wdl.get(outcome, 0) + 1

        fide_inputs.append(
            {
                "est_fide": side_sum.get("est_fide"),
                "non_book_moves": side_sum.get("non_book_moves", 0),
            }
        )

        trends.append(
            {
                "game_id": gid,
                "date": g["date"] or "",
                "opponent": g["black"] if side == "white" else g["white"],
                "side": side,
                "result": outcome,
                "accuracy": side_sum.get("accuracy"),
                "est_fide": side_sum.get("est_fide"),
                "opening_acc": (side_sum.get("phases") or {}).get("opening", {}).get("accuracy"),
                "middlegame_acc": (side_sum.get("phases") or {}).get("middlegame", {}).get("accuracy"),
                "endgame_acc": (side_sum.get("phases") or {}).get("endgame", {}).get("accuracy"),
            }
        )

        g_plies = plies_by_game[gid]
        max_ply = g["total_plies"] or (max(g_plies.keys()) if g_plies else 0)
        book_end = g["book_end_ply"] or 0

        # Opening stats
        eco = g["eco"] or "—"
        op_name = g["opening_name"] or "Unknown Opening"
        op_key = (eco, op_name, side)
        og = opening_groups.setdefault(
            op_key,
            {
                "eco": eco,
                "opening_name": op_name,
                "color": side,
                "games": 0,
                "wins": 0,
                "draws": 0,
                "losses": 0,
                "opening_accs": [],
                "book_exit_evals": [],
                "plus5_evals": [],
            },
        )
        og["games"] += 1
        if outcome == "win":
            og["wins"] += 1
        elif outcome == "draw":
            og["draws"] += 1
        elif outcome == "loss":
            og["losses"] += 1
        op_acc = (side_sum.get("phases") or {}).get("opening", {}).get("accuracy")
        if op_acc is not None:
            og["opening_accs"].append(op_acc)
        if book_end in g_plies and g_plies[book_end]["eval_cp"] is not None:
            ev = g_plies[book_end]["eval_cp"] / 100.0
            og["book_exit_evals"].append(ev if side == "white" else -ev)
        plus5_ply = min(max_ply, book_end + 10)
        if plus5_ply in g_plies and g_plies[plus5_ply]["eval_cp"] is not None:
            ev5 = g_plies[plus5_ply]["eval_cp"] / 100.0
            og["plus5_evals"].append(ev5 if side == "white" else -ev5)

        reached_up2 = False
        reached_up4 = False
        reached_down2 = False
        eg_up15 = False
        eg_down15 = False
        eg_type = g["endgame_type"] if "endgame_type" in g.keys() else None
        eg_grp = None
        if eg_type:
            eg_grp = endgame_groups.setdefault(
                eg_type,
                {
                    "endgame_type": eg_type,
                    "label": ENDGAME_LABELS.get(eg_type, eg_type),
                    "games": 0,
                    "moves": 0,
                    "blunders": 0,
                    "accs": [],
                    "wb": [],
                    "up15_games": 0,
                    "up15_wins": 0,
                    "down15_games": 0,
                    "down15_saved": 0,
                },
            )
            eg_grp["games"] += 1

        for ply_idx in range(1, max_ply + 1):
            p = g_plies.get(ply_idx)
            if p is None or p["side"] != side:
                continue
            prev = g_plies.get(ply_idx - 1)
            win_before = (
                mover_win_pct(prev["win_pct_white"], side)
                if prev and prev["win_pct_white"] is not None
                else 50.0
            )
            cls = p["classification"] or "good"
            if cls in total_cls:
                total_cls[cls] += 1

            # Advantage tracking (mover POV pawns)
            if p["eval_cp"] is not None:
                mover_pawns = (p["eval_cp"] if side == "white" else -p["eval_cp"]) / 100.0
                if mover_pawns >= 2.0:
                    reached_up2 = True
                if mover_pawns >= 4.0:
                    reached_up4 = True
                if mover_pawns <= -2.0:
                    reached_down2 = True
                if (p["phase"] == "endgame") and eg_grp is not None:
                    if mover_pawns >= 1.5:
                        eg_up15 = True
                    if mover_pawns <= -1.5:
                        eg_down15 = True

            if cls != "book":
                total_non_book_moves += 1
                if p["cp_loss"] is not None:
                    all_cp_losses.append(float(p["cp_loss"]))
                if p["accuracy"] is not None:
                    all_accs.append(float(p["accuracy"]))
                    all_wb.append(win_before)
                pv_gap = float(p["pv_gap_win_pct"] or 0.0)
                if pv_gap >= 8.0 and p["win_drop"] is not None:
                    sharp_losses.append(float(p["win_drop"]))
                elif pv_gap < 3.0 and p["win_drop"] is not None:
                    quiet_losses.append(float(p["win_drop"]))

            ph = p["phase"] or "middlegame"
            if ph in phase_moves:
                phase_moves[ph] += 1
                if cls == "blunder":
                    phase_blunders[ph] += 1
                if p["accuracy"] is not None:
                    phase_accs[ph].append(float(p["accuracy"]))
                    phase_wb[ph].append(win_before)
                if p["cp_loss"] is not None:
                    phase_cp[ph].append(float(p["cp_loss"]))
            if ph == "endgame" and eg_grp is not None:
                eg_grp["moves"] += 1
                if cls == "blunder":
                    eg_grp["blunders"] += 1
                if p["accuracy"] is not None:
                    eg_grp["accs"].append(float(p["accuracy"]))
                    eg_grp["wb"].append(win_before)

            # Clock bucket tracking
            clk = p["clock_seconds"]
            if clk is not None and cls != "book" and p["accuracy"] is not None:
                for label, lo, hi in CLOCK_BUCKETS:
                    if lo <= clk < hi:
                        b = bucket_data[label]
                        b["moves"] += 1
                        if cls == "blunder":
                            b["blunders"] += 1
                        elif cls == "mistake":
                            b["mistakes"] += 1
                        b["accs"].append(float(p["accuracy"]))
                        b["wb"].append(win_before)
                        break

            spent = p["time_spent_seconds"]
            if spent is not None and cls != "book" and p["accuracy"] is not None:
                grp = impulsive_moves if spent < 3.0 else thoughtful_moves
                grp["moves"] += 1
                if cls == "blunder":
                    grp["blunders"] += 1
                grp["accs"].append(float(p["accuracy"]))
                grp["wb"].append(win_before)

            # Blunder Drill candidate
            if (
                cls in ("mistake", "miss", "blunder")
                and prev is not None
                and p["best_move_uci"]
                and p["uci"] != p["best_move_uci"]
            ):
                pstat = puzzle_map.get((gid, ply_idx), {"solved": False, "attempts": 0})
                blunder_drills.append(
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
                        "win_drop": round(float(p["win_drop"] or 0.0), 1),
                        "classification": cls,
                        "comment": p["comment"],
                        "opening_name": op_name,
                        "date": g["date"] or "",
                        "opponent": g["black"] if side == "white" else g["white"],
                        "solved": pstat["solved"],
                        "attempts": pstat["attempts"],
                    }
                )

        if reached_up2:
            conv_stats["up2_games"] += 1
            if outcome == "win":
                conv_stats["up2_wins"] += 1
        if reached_up4:
            conv_stats["up4_games"] += 1
            if outcome == "win":
                conv_stats["up4_wins"] += 1
        if reached_down2:
            conv_stats["down2_games"] += 1
            if outcome in ("win", "draw"):
                conv_stats["down2_saved"] += 1
        if eg_grp is not None:
            if eg_up15:
                eg_grp["up15_games"] += 1
                if outcome == "win":
                    eg_grp["up15_wins"] += 1
            if eg_down15:
                eg_grp["down15_games"] += 1
                if outcome in ("win", "draw"):
                    eg_grp["down15_saved"] += 1

    # Aggregates
    fide = estimate_calibrated_fide(fide_inputs)
    overall_acc = aggregate_accuracy(all_accs, all_wb)
    avg_acpl = round(sum(all_cp_losses) / len(all_cp_losses), 1) if all_cp_losses else None

    phases_out: dict[str, Any] = {}
    for ph in ("opening", "middlegame", "endgame"):
        acc = aggregate_accuracy(phase_accs[ph], phase_wb[ph])
        acpl = round(sum(phase_cp[ph]) / len(phase_cp[ph]), 1) if phase_cp[ph] else None
        phases_out[ph] = {
            "accuracy": acc,
            "acpl": acpl,
            "est_fide": estimate_phase_fide(acc, acpl),
            "moves": phase_moves[ph],
            "blunders": phase_blunders[ph],
            "blunder_rate": round(100.0 * phase_blunders[ph] / phase_moves[ph], 1)
            if phase_moves[ph]
            else 0.0,
        }

    cls_rates = {
        k: {
            "count": total_cls[k],
            "per_100": round(100.0 * total_cls[k] / max(1, total_non_book_moves), 1)
            if k != "book"
            else 0.0,
        }
        for k in CLS_KEYS
    }

    openings_out: list[dict[str, Any]] = []
    for og in opening_groups.values():
        n = og["games"]
        openings_out.append(
            {
                "eco": og["eco"],
                "opening_name": og["opening_name"],
                "color": og["color"],
                "games": n,
                "wins": og["wins"],
                "draws": og["draws"],
                "losses": og["losses"],
                "win_rate": round(100.0 * og["wins"] / n, 1),
                "opening_accuracy": round(sum(og["opening_accs"]) / len(og["opening_accs"]), 1)
                if og["opening_accs"]
                else None,
                "book_exit_eval": round(sum(og["book_exit_evals"]) / len(og["book_exit_evals"]), 2)
                if og["book_exit_evals"]
                else None,
                "plus5_eval": round(sum(og["plus5_evals"]) / len(og["plus5_evals"]), 2)
                if og["plus5_evals"]
                else None,
            }
        )
    openings_out.sort(key=lambda x: (-x["games"], (x["plus5_eval"] or 0.0)))

    clock_buckets_out: list[dict[str, Any]] = []
    for label, _, _ in CLOCK_BUCKETS:
        b = bucket_data[label]
        if b["moves"] == 0:
            continue
        clock_buckets_out.append(
            {
                "label": label,
                "moves": b["moves"],
                "blunders": b["blunders"],
                "mistakes": b["mistakes"],
                "blunder_rate": round(100.0 * b["blunders"] / b["moves"], 1),
                "accuracy": aggregate_accuracy(b["accs"], b["wb"]),
            }
        )

    impulsive_out = None
    if impulsive_moves["moves"] >= 3 and thoughtful_moves["moves"] >= 3:
        impulsive_out = {
            "fast_moves": impulsive_moves["moves"],
            "fast_blunder_rate": round(100.0 * impulsive_moves["blunders"] / impulsive_moves["moves"], 1),
            "fast_accuracy": aggregate_accuracy(impulsive_moves["accs"], impulsive_moves["wb"]),
            "normal_moves": thoughtful_moves["moves"],
            "normal_blunder_rate": round(100.0 * thoughtful_moves["blunders"] / thoughtful_moves["moves"], 1),
            "normal_accuracy": aggregate_accuracy(thoughtful_moves["accs"], thoughtful_moves["wb"]),
        }

    conversion_out = {
        "up2_games": conv_stats["up2_games"],
        "up2_win_rate": round(100.0 * conv_stats["up2_wins"] / conv_stats["up2_games"], 1)
        if conv_stats["up2_games"]
        else None,
        "up4_games": conv_stats["up4_games"],
        "up4_win_rate": round(100.0 * conv_stats["up4_wins"] / conv_stats["up4_games"], 1)
        if conv_stats["up4_games"]
        else None,
        "down2_games": conv_stats["down2_games"],
        "down2_save_rate": round(100.0 * conv_stats["down2_saved"] / conv_stats["down2_games"], 1)
        if conv_stats["down2_games"]
        else None,
    }

    # Build data-backed weak-point diagnostics
    weak_points: list[dict[str, Any]] = []
    valid_phases = [
        (ph, phases_out[ph]["accuracy"], phases_out[ph]["moves"])
        for ph in ("opening", "middlegame", "endgame")
        if phases_out[ph]["accuracy"] is not None and phases_out[ph]["moves"] >= 5
    ]
    if len(valid_phases) >= 2:
        valid_phases.sort(key=lambda x: x[1])
        weak_ph, weak_acc, _ = valid_phases[0]
        best_ph, best_acc, _ = valid_phases[-1]
        gap = round(best_acc - weak_acc, 1)
        if gap >= 5.0:
            weak_points.append(
                {
                    "id": "phase_gap",
                    "severity": "high" if gap >= 12.0 else "medium",
                    "title": f"{weak_ph.capitalize()} trails {best_ph} by {gap:.1f}% accuracy",
                    "metric": f"{weak_acc:.1f}% vs {best_acc:.1f}%",
                    "advice": f"Prioritize studying {weak_ph} structures and converting key decisions in that phase.",
                }
            )

    low_clk = next((b for b in clock_buckets_out if b["label"] == "<30s"), None)
    hi_clk = next((b for b in clock_buckets_out if b["label"] in (">5m", "2–5m")), None)
    if low_clk and hi_clk and low_clk["moves"] >= 3 and low_clk["blunder_rate"] - hi_clk["blunder_rate"] >= 8.0:
        weak_points.append(
            {
                "id": "time_trouble",
                "severity": "high",
                "title": f"Time-trouble blunder surge under 30s",
                "metric": f"{low_clk['blunder_rate']:.1f}% blunders vs {hi_clk['blunder_rate']:.1f}%",
                "advice": "Spend less time on routine opening/middlegame moves to preserve a 2+ minute cushion.",
            }
        )

    if impulsive_out and impulsive_out["fast_blunder_rate"] - impulsive_out["normal_blunder_rate"] >= 6.0:
        weak_points.append(
            {
                "id": "impulsive_moves",
                "severity": "medium",
                "title": "Fast moves (<3s) produce far more blunders",
                "metric": f"{impulsive_out['fast_blunder_rate']:.1f}% vs {impulsive_out['normal_blunder_rate']:.1f}%",
                "advice": "Take at least 5 seconds for a blunder check (checks, captures, threats) before moving.",
            }
        )

    if conversion_out["up2_games"] >= 2 and (conversion_out["up2_win_rate"] or 0) < 75.0:
        weak_points.append(
            {
                "id": "conversion",
                "severity": "high" if (conversion_out["up2_win_rate"] or 0) < 55.0 else "medium",
                "title": "Missed conversions from +2.0 or better",
                "metric": f"{conversion_out['up2_win_rate']:.0f}% win rate ({conv_stats['up2_wins']}/{conv_stats['up2_games']})",
                "advice": "When up decisively, simplify pieces and eliminate opponent counterplay first.",
            }
        )

    leaky_openings = [o for o in openings_out if o["plus5_eval"] is not None and o["plus5_eval"] <= -0.8]
    if leaky_openings:
        worst = min(leaky_openings, key=lambda o: o["plus5_eval"])
        weak_points.append(
            {
                "id": "opening_leak",
                "severity": "medium",
                "title": f"Struggling after {worst['eco']} {worst['opening_name']} ({worst['color']})",
                "metric": f"{worst['plus5_eval']:+.2f} eval 5 moves post-book",
                "advice": "Review the first 5 moves after book exit to fix recurring early inaccuracies.",
            }
        )

    if sharp_losses and quiet_losses:
        avg_sharp = sum(sharp_losses) / len(sharp_losses)
        avg_quiet = sum(quiet_losses) / len(quiet_losses)
        if avg_sharp - avg_quiet >= 4.0:
            weak_points.append(
                {
                    "id": "tactical_sharpness",
                    "severity": "medium",
                    "title": "Accuracy dips sharply in forcing tactical positions",
                    "metric": f"{avg_sharp:.1f}% avg drop vs {avg_quiet:.1f}% quiet",
                    "advice": "Practice your Blunder Drills regularly to sharpen candidate-move calculation.",
                }
            )

    endgames_out: list[dict[str, Any]] = []
    for eg in endgame_groups.values():
        m_cnt = eg["moves"]
        bl_rate = round(100.0 * eg["blunders"] / m_cnt, 1) if m_cnt else 0.0
        conv_rate = round(100.0 * eg["up15_wins"] / eg["up15_games"], 1) if eg["up15_games"] else None
        save_rate = round(100.0 * eg["down15_saved"] / eg["down15_games"], 1) if eg["down15_games"] else None
        endgames_out.append(
            {
                "endgame_type": eg["endgame_type"],
                "label": eg["label"],
                "games": eg["games"],
                "moves": m_cnt,
                "accuracy": aggregate_accuracy(eg["accs"], eg["wb"]),
                "blunders": eg["blunders"],
                "blunder_rate": bl_rate,
                "conversion_rate": conv_rate,
                "conversion_games": eg["up15_games"],
                "save_rate": save_rate,
                "save_games": eg["down15_games"],
            }
        )
    endgames_out.sort(key=lambda x: (-x["games"], x["accuracy"] or 0.0))

    weak_eg = [
        e for e in endgames_out
        if e["games"] >= 3 and (
            (e["conversion_rate"] is not None and e["conversion_rate"] < 55.0)
            or e["blunder_rate"] >= 12.0
        )
    ]
    if weak_eg:
        w = weak_eg[0]
        detail_metric = (
            f"{w['conversion_rate']:.0f}% conversion"
            if (w["conversion_rate"] is not None and w["conversion_rate"] < 55.0)
            else f"{w['blunder_rate']:.1f}% blunders"
        )
        weak_points.append(
            {
                "id": "endgame_type_weakness",
                "severity": "medium",
                "title": f"{w['label']} endgames need practice",
                "metric": f"{detail_metric} ({w['games']} games)",
                "advice": f"Drill your {w['label']} positions in Studies -> Endgame Studies.",
            }
        )

    blunder_drills.sort(key=lambda d: (d["solved"], -d["win_drop"]))

    return {
        "active_player": player,
        "using_all_sides": using_all_sides,
        "available_players": available_players,
        "games_analyzed": len(perspectives),
        "overview": {
            "fide": fide,
            "accuracy": overall_acc,
            "acpl": avg_acpl,
            "non_book_moves": total_non_book_moves,
            "wdl": wdl,
        },
        "phases": phases_out,
        "trends": trends,
        "classifications": cls_rates,
        "weak_points": weak_points,
        "openings": openings_out,
        "clock_buckets": clock_buckets_out,
        "impulsive": impulsive_out,
        "conversion": conversion_out,
        "endgames": endgames_out,
        "blunder_drills": blunder_drills,
    }
