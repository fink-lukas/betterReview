"""Tests for Studies SM-2 persistence, scoped transitions, diverged PV safety, endgame completion, and Opening Tree dedup."""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import chess
import chess.engine
import pytest

from app.db import get_conn, init_db, set_db_path, update_settings
from app.insights import compute_insights
from app.opening_tree import index_game_transitions, query_position, query_subtree
from app.studies import (
    _build_opening_line,
    evaluate_endgame_step,
    get_studies,
    record_study_review,
)


def _insert_opening_mistake_game(
    conn,
    gid: str,
    *,
    white: str = "Hero",
    black: str = "Opp",
    result: str = "0-1",
    date: str = "2026-06-01",
    played_at: str | None = None,
    environment: str = "online",
    time_class: str = "rapid",
    pgn: str = "1. e4 e5 2. Qh5 0-1",
    win_drop: float = 12.0,
) -> str:
    ts = played_at or f"{date}T12:00:00Z"
    conn.execute(
        """
        INSERT INTO games (
            id, source, pgn, white, black, result, date, played_at,
            environment, time_class, eco, opening_name, book_end_ply, status, created_at
        ) VALUES (?, 'pgn', ?, ?, ?, ?, ?, ?, ?, ?, 'C20', 'Open Game', 2, 'completed', ?)
        """,
        (gid, pgn, white, black, result, date, ts, environment, time_class, ts),
    )
    index_game_transitions(conn, gid, pgn)
    fen_before = "rnbqkbnr/pppp1ppp/8/4p3/4P3/8/PPPP1PPP/RNBQKBNR w KQkq - 0 2"
    pos_key = chess.Board(fen_before).epd()
    conn.execute(
        """
        INSERT INTO plies (game_id, ply, move_number, side, fen, win_pct_white, pv_json)
        VALUES (?, 2, 1, 'black', ?, 50.0, ?)
        """,
        (gid, fen_before, json.dumps([{"uci_line": ["g1f3", "b8c6", "f1b5", "a7a6"]}])),
    )
    conn.execute(
        """
        INSERT INTO plies (
            game_id, ply, move_number, side, uci, san, fen, eval_cp, win_pct_white,
            best_move_uci, best_move_san, win_drop, phase, classification, comment
        ) VALUES (?, 3, 2, 'white', 'd1h5', 'Qh5', ?, -150, 35.0, 'g1f3', 'Nf3', ?, 'opening', 'mistake', 'Mistake')
        """,
        (gid, fen_before, win_drop),
    )
    return pos_key


def test_opening_sm2_persists_across_new_cluster_head(tmp_path: Path):
    set_db_path(tmp_path / "sm2_pos.db")
    init_db()
    with get_conn() as conn:
        pos_key = _insert_opening_mistake_game(conn, "g-old", played_at="2026-06-01T10:00:00Z")

    # Review the initial card twice cleanly -> reps=2, interval=3.0, ef=2.7, attempts=2
    r1 = record_study_review(
        game_id="g-old", ply=3, outcome="clean", card_type="opening", position_key=pos_key
    )
    r2 = record_study_review(
        game_id="g-old", ply=3, outcome="clean", card_type="opening", position_key=pos_key
    )
    assert r1["repetitions"] == 1
    assert r2["repetitions"] == 2
    assert r2["interval_days"] == 3.0
    assert r2["attempts"] == 2

    # Import a newer game reaching the same position_key -> becomes new cluster head!
    with get_conn() as conn:
        _insert_opening_mistake_game(conn, "g-new", played_at="2026-06-05T10:00:00Z")

    studies = get_studies(player="Hero")
    assert len(studies["opening_studies"]) == 1
    card = studies["opening_studies"][0]
    assert card["game_id"] == "g-new"
    assert card["position_key"] == pos_key
    assert card["solved"] is True
    assert card["repetitions"] == 2
    assert card["interval_days"] == 3.0
    assert card["attempts"] == 2
    assert card["ease_factor"] == 2.7
    assert card["is_due"] is False

    # Reviewing the new cluster head inherits prior SM-2 state & syncs both rows
    r3 = record_study_review(
        game_id="g-new", ply=3, outcome="clean", card_type="opening", position_key=pos_key
    )
    assert r3["repetitions"] == 3
    assert r3["interval_days"] == 8.1
    assert r3["attempts"] == 3

    with get_conn() as conn:
        rows = conn.execute(
            "SELECT game_id, repetitions, interval_days, attempts FROM puzzle_progress "
            "WHERE card_type = 'opening' AND position_key = ? ORDER BY game_id",
            (pos_key,),
        ).fetchall()
    assert len(rows) == 2
    for row in rows:
        assert row["repetitions"] == 3
        assert row["interval_days"] == 8.1
        assert row["attempts"] == 3


def test_opening_pluralization_grammar(tmp_path: Path):
    set_db_path(tmp_path / "plural.db")
    init_db()
    with get_conn() as conn:
        _insert_opening_mistake_game(conn, "one-g", played_at="2026-06-01T12:00:00Z")

    card = get_studies(player="Hero")["opening_studies"][0]
    assert "Reached in 1 game " in card["context"]
    assert "1 games" not in card["context"]
    assert "(mistake in 1: won 0, drew 0, lost 1)." in card["context"]
    assert "You played Qh5 1 time " in card["context"]
    assert "1 times" not in card["context"]

    # Add second game to confirm plural form
    with get_conn() as conn:
        _insert_opening_mistake_game(conn, "two-g", played_at="2026-06-02T12:00:00Z")

    card2 = get_studies(player="Hero")["opening_studies"][0]
    assert "Reached in 2 games " in card2["context"]
    assert "You played Qh5 2 times " in card2["context"]


def test_scoped_reach_map_and_opp_reply_lookup(tmp_path: Path):
    set_db_path(tmp_path / "scoped.db")
    init_db()
    update_settings({"my_usernames": ["Hero"]})

    with get_conn() as conn:
        # 1 Hero online rapid game with mistake at 1.e4 e5 (pos_key after 1...e5)
        pos_key = _insert_opening_mistake_game(
            conn,
            "hero-online",
            white="Hero",
            black="OppA",
            environment="online",
            time_class="rapid",
            pgn="1. e4 e5 2. Qh5 0-1",
        )
        # 3 OtherPlayer OTB blitz games hitting the same position & answering 2.Nf3 with 2...d6
        for i in range(3):
            gid = f"other-otb-{i}"
            pgn = "1. e4 e5 2. Nf3 d6 1-0"
            conn.execute(
                """
                INSERT INTO games (
                    id, source, pgn, white, black, result, date, played_at,
                    environment, time_class, status, created_at
                ) VALUES (?, 'pgn', ?, 'OtherPlayer', 'OppB', '1-0', '2026-06-01', '2026-06-01T12:00:00Z',
                          'otb', 'blitz', 'completed', '2026-06-01T12:00:00Z')
                """,
                (gid, pgn),
            )
            index_game_transitions(conn, gid, pgn)

    # Scoped to Hero + online + rapid: reach MUST be 1, opp_reply_lookup MUST NOT include OtherPlayer's 2...d6
    card = get_studies(player="Hero", environment="online", time_class="rapid")["opening_studies"][0]
    assert card["position_key"] == pos_key
    assert "Reached in 1 game " in card["context"]
    assert card["training_line"][1]["san"] == "Nc6"  # from PV, NOT OtherPlayer's d6


def test_build_opening_line_diverged_pv_safety():
    fen_before = "rnbqkbnr/pppp1ppp/8/4p3/4P3/8/PPPP1PPP/RNBQKBNR w KQkq - 0 2"
    board_after_nf3 = chess.Board(fen_before)
    board_after_nf3.push_uci("g1f3")
    key_after_nf3 = board_after_nf3.epd()

    # Case 1: Opponent's common reply (d7d6) matches MultiPV line 2 -> switch to line 2!
    pv_with_alt = json.dumps([
        {"uci_line": ["g1f3", "b8c6", "f1b5", "a7a6"]},
        {"uci_line": ["g1f3", "d7d6", "d2d4", "e5d4"]},
    ])
    line_switched = _build_opening_line(
        fen_before, "g1f3", pv_with_alt, {key_after_nf3: "d7d6"}
    )
    assert [s["san"] for s in line_switched] == ["Nf3", "d6", "d4"]

    # Case 2: Opponent's common reply (f7f6) is in NO MultiPV line -> stop after step 0 (no Bb5!)
    line_stopped = _build_opening_line(
        fen_before, "g1f3", pv_with_alt, {key_after_nf3: "f7f6"}
    )
    assert [s["san"] for s in line_stopped] == ["Nf3"]


def _make_fake_engine_manager(
    *,
    ev_override: dict | None = None,
    reply_uci: str | None = None,
    score_white: chess.engine.Score | None = None,
):
    em = MagicMock()
    em.evaluate_single_move = AsyncMock(
        return_value=ev_override
        or {
            "win_drop": 0.0,
            "win_pct_white": 92.0,
            "best_uci": "e1d1",
            "best_san": "Kd1",
            "eval_cp": 500,
            "mate_in": None,
        }
    )

    class _DummyLock:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return None

    fake_engine = MagicMock()
    pv_list = [chess.Move.from_uci(reply_uci)] if reply_uci else []
    pov_score = chess.engine.PovScore(score_white or chess.engine.Cp(450), chess.WHITE)
    fake_engine.analyse = AsyncMock(return_value={"pv": pv_list, "score": pov_score})
    em.ensure_explorer = AsyncMock(return_value=fake_engine)
    em.best_move_reply = AsyncMock(return_value={"pv": pv_list, "score": pov_score})
    em._explorer_lock = _DummyLock()
    return em


@pytest.mark.asyncio
async def test_endgame_step_target_completion_and_terminal_states():
    # 1. Convert objective completes at moves_played=5 (step_num=6) with >=88% win chances
    em_conv = _make_fake_engine_manager(
        ev_override={
            "win_drop": 0.0,
            "win_pct_white": 95.0,
            "best_uci": "h4f4",
            "best_san": "Rf4",
            "eval_cp": 700,
            "mate_in": None,
        },
        reply_uci="g6h6",
        score_white=chess.engine.Cp(700),
    )
    fen_krk = "8/8/6k1/4K3/7R/8/8/8 w - - 0 40"
    res_not_done = await evaluate_endgame_step(
        fen=fen_krk,
        user_uci="h4f4",
        objective="convert",
        difficulty="club",
        engine_manager=em_conv,
        settings={},
        moves_played=4,
    )
    assert res_not_done["study_complete"] is False

    res_conv_done = await evaluate_endgame_step(
        fen=fen_krk,
        user_uci="h4f4",
        objective="convert",
        difficulty="club",
        engine_manager=em_conv,
        settings={},
        moves_played=5,
    )
    assert res_conv_done["study_complete"] is True
    assert res_conv_done["game_over"] is False

    # 2. Defend objective completes at moves_played=5 (step_num=6) when holding >=35% chances
    em_def = _make_fake_engine_manager(
        ev_override={
            "win_drop": 0.0,
            "win_pct_white": 50.0,
            "best_uci": "e5d5",
            "best_san": "Kd5",
            "eval_cp": 0,
            "mate_in": None,
        },
        reply_uci="g6f6",
        score_white=chess.engine.Cp(0),
    )
    res_def_done = await evaluate_endgame_step(
        fen=fen_krk,
        user_uci="e5d5",
        objective="defend",
        difficulty="club",
        engine_manager=em_def,
        settings={},
        moves_played=5,
    )
    assert res_def_done["study_complete"] is True

    # 3. Opponent reply delivers checkmate -> rep_mate == 0, rep_cp == -10000, rep_win_w == 0.0
    fen_pre_mate = "6k1/8/8/8/8/8/r4PPP/7K w - - 0 50"
    em_mate = _make_fake_engine_manager(
        ev_override={
            "win_drop": 0.0,
            "win_pct_white": 50.0,
            "best_uci": "h2h3",
            "best_san": "h3",
            "eval_cp": 0,
            "mate_in": None,
        },
        reply_uci="a2a1",
        score_white=chess.engine.Mate(0),
    )
    res_mate = await evaluate_endgame_step(
        fen=fen_pre_mate,
        user_uci="h1g1",
        objective="defend",
        difficulty="club",
        engine_manager=em_mate,
        settings={},
    )
    assert res_mate["game_over"] is True
    assert res_mate["study_complete"] is True
    assert res_mate["mate_in"] == 0
    assert res_mate["eval_cp"] == -10000
    assert res_mate["win_pct_white"] == 0.0

    # 4. Opponent reply causes stalemate -> rep_mate=None, rep_cp=0, rep_win_w=50.0
    fen_pre_stale = "8/8/8/8/2q5/2k5/8/1K6 w - - 0 60"
    em_stale = _make_fake_engine_manager(
        ev_override={
            "win_drop": 0.0,
            "win_pct_white": 50.0,
            "best_uci": "b1a1",
            "best_san": "Ka1",
            "eval_cp": 0,
            "mate_in": None,
        },
        reply_uci="c4b3",
        score_white=chess.engine.Cp(-500),
    )
    res_stale = await evaluate_endgame_step(
        fen=fen_pre_stale,
        user_uci="b1a1",
        objective="defend",
        difficulty="club",
        engine_manager=em_stale,
        settings={},
    )
    assert res_stale["game_over"] is True
    assert res_stale["study_complete"] is True
    assert res_stale["mate_in"] is None
    assert res_stale["eval_cp"] == 0
    assert res_stale["win_pct_white"] == 50.0


def test_endgame_step_claim_draw_fifty_move_rule():
    # Test claim_draw=True on user move causing 50-move rule draw (halfmove clock = 99 before user move)
    fen_99 = "8/8/6k1/4K3/7R/8/8/8 w - - 99 90"
    em = _make_fake_engine_manager(
        ev_override={
            "win_drop": 0.0,
            "win_pct_white": 50.0,
            "best_uci": "h4f4",
            "best_san": "Rf4",
            "eval_cp": 0,
            "mate_in": None,
        }
    )
    import asyncio

    res = asyncio.run(
        evaluate_endgame_step(
            fen=fen_99,
            user_uci="h4f4",
            objective="defend",
            difficulty="club",
            engine_manager=em,
            settings={},
        )
    )
    assert res["game_over"] is True
    assert res["study_complete"] is True
    assert res["reason"] == "Draw reached."
    assert res["reply_uci"] is None


def test_opening_tree_repetition_deduplication(tmp_path: Path):
    set_db_path(tmp_path / "ot_dedup.db")
    init_db()
    update_settings({"my_usernames": ["Hero"]})

    # Single game that reaches start position TWICE (1. Nf3 Nf6 2. Ng1 Ng8 3. Nf3)
    # Wait: after 2...Ng8, castling rights and en passant match start position -> same epd()!
    rep_pgn = "1. Nf3 Nf6 2. Ng1 Ng8 3. Nf3 1-0"
    with get_conn() as conn:
        conn.execute(
            """
            INSERT INTO games (
                id, source, pgn, white, black, result, date, played_at,
                environment, time_class, status, created_at
            ) VALUES ('rep-1', 'pgn', ?, 'Hero', 'Opp', '1-0', '2026-06-01', '2026-06-01T12:00:00Z',
                      'online', 'rapid', 'completed', '2026-06-01T12:00:00Z')
            """,
            (rep_pgn,),
        )
        index_game_transitions(conn, "rep-1", rep_pgn)

    pos = query_position(fen=chess.STARTING_FEN, perspective="white")
    assert pos["summary"]["games"] == 1
    nf3 = next(m for m in pos["moves"] if m["move_san"] == "Nf3")
    assert nf3["games"] == 1
    assert nf3["white_wins"] == 1

    sub = query_subtree(fen=chess.STARTING_FEN, max_depth=2, min_games=1, perspective="white")
    nf3_edge = next(c for c in sub["children"] if c["move_san"] == "Nf3")
    assert nf3_edge["games"] == 1
    assert nf3_edge["wins"] == 1


def test_chronological_ordering_with_dotted_dates(tmp_path: Path):
    set_db_path(tmp_path / "dates.db")
    init_db()
    update_settings({"my_usernames": ["Hero"]})

    with get_conn() as conn:
        # g-may has played_at=NULL and dotted date '2026.05.20' (older than 2026-06-01)
        # Without REPLACE(date, '.', '-'), '2026.05.20' would sort AFTER '2026-06-01' because '.' (46) > '-' (45)!
        conn.execute(
            """
            INSERT INTO games (
                id, source, pgn, white, black, result, date, played_at,
                environment, time_class, status, created_at
            ) VALUES ('g-may', 'pgn', '1. e4 e5 1-0', 'Hero', 'MayOpp', '1-0', '2026.05.20', NULL,
                      'online', 'rapid', 'completed', '2026-06-10T00:00:00Z')
            """
        )
        index_game_transitions(conn, "g-may", "1. e4 e5 1-0")
        conn.execute(
            """
            INSERT INTO games (
                id, source, pgn, white, black, result, date, played_at,
                environment, time_class, status, created_at
            ) VALUES ('g-jun', 'pgn', '1. e4 e5 0-1', 'Hero', 'JunOpp', '0-1', '2026-06-01', NULL,
                      'online', 'rapid', 'completed', '2026-06-01T00:00:00Z')
            """
        )
        index_game_transitions(conn, "g-jun", "1. e4 e5 0-1")

    # insights trends are ASC (oldest first)
    ins = compute_insights(player="Hero")
    assert [t["game_id"] for t in ins["trends"]] == ["g-may", "g-jun"]

    # opening_tree games are DESC (newest first)
    pos = query_position(fen=chess.STARTING_FEN, perspective="white")
    assert [g["game_id"] for g in pos["games"]] == ["g-jun", "g-may"]
