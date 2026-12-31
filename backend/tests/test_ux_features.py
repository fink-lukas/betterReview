"""Tests for bulk import exclusion filters, Library slice stats, and bulk update/delete/export."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

import httpx
from fastapi.testclient import TestClient

from app.db import get_conn, init_db, set_db_path
from app.importers import iter_chesscom_games_since, iter_lichess_games_since
from app.main import app

LONG_PGN = '[Event "Live"]\n[White "Hero"]\n[Black "Opp"]\n[Result "1-0"]\n\n1. e4 e5 2. Nf3 Nc6 3. Bb5 a6 4. Ba4 Nf6 5. O-O Be7 6. Re1 b5 7. Bb3 d6 1-0'
SHORT_PGN = '[Event "Live"]\n[White "Hero"]\n[Black "Opp"]\n[Result "1-0"]\n\n1. e4 e5 2. Nf3 1-0'


async def test_chesscom_bulk_exclusion_filters(tmp_path: Path):
    set_db_path(tmp_path / "ux_cc.db")
    init_db()

    ts_jun_10 = int(datetime(2026, 6, 10, 12, 0, tzinfo=timezone.utc).timestamp())
    ts_jun_25 = int(datetime(2026, 6, 25, 12, 0, tzinfo=timezone.utc).timestamp())

    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if url.endswith("/games/archives"):
            return httpx.Response(
                200,
                json={
                    "archives": [
                        "https://api.chess.com/pub/player/hero/games/2026/05",
                        "https://api.chess.com/pub/player/hero/games/2026/06",
                        "https://api.chess.com/pub/player/hero/games/2026/07",
                    ]
                },
            )
        if url.endswith("/2026/06"):
            return httpx.Response(
                200,
                json={
                    "games": [
                        # Keep: rapid, rated, white, 7 moves, inside date range
                        {
                            "url": "https://www.chess.com/game/live/1",
                            "pgn": LONG_PGN,
                            "rules": "chess",
                            "rated": True,
                            "end_time": ts_jun_10,
                            "time_control": "600",
                            "time_class": "rapid",
                            "white": {"username": "Hero", "rating": 1800},
                            "black": {"username": "Opp1", "rating": 1790},
                        },
                        # Exclude: bullet
                        {
                            "url": "https://www.chess.com/game/live/2",
                            "pgn": LONG_PGN,
                            "rules": "chess",
                            "rated": True,
                            "end_time": ts_jun_10,
                            "time_control": "60",
                            "time_class": "bullet",
                            "white": {"username": "Hero", "rating": 1800},
                            "black": {"username": "Opp2", "rating": 1790},
                        },
                        # Exclude: casual
                        {
                            "url": "https://www.chess.com/game/live/3",
                            "pgn": LONG_PGN,
                            "rules": "chess",
                            "rated": False,
                            "end_time": ts_jun_10,
                            "time_control": "600",
                            "time_class": "rapid",
                            "white": {"username": "Hero", "rating": 1800},
                            "black": {"username": "Opp3", "rating": 1790},
                        },
                        # Exclude: black (color filter white)
                        {
                            "url": "https://www.chess.com/game/live/4",
                            "pgn": LONG_PGN,
                            "rules": "chess",
                            "rated": True,
                            "end_time": ts_jun_10,
                            "time_control": "600",
                            "time_class": "rapid",
                            "white": {"username": "Opp4", "rating": 1800},
                            "black": {"username": "Hero", "rating": 1790},
                        },
                        # Exclude: too short (< 6 moves)
                        {
                            "url": "https://www.chess.com/game/live/5",
                            "pgn": SHORT_PGN,
                            "rules": "chess",
                            "rated": True,
                            "end_time": ts_jun_10,
                            "time_control": "600",
                            "time_class": "rapid",
                            "white": {"username": "Hero", "rating": 1800},
                            "black": {"username": "Opp5", "rating": 1790},
                        },
                        # Exclude: after until_date (2026-06-20)
                        {
                            "url": "https://www.chess.com/game/live/6",
                            "pgn": LONG_PGN,
                            "rules": "chess",
                            "rated": True,
                            "end_time": ts_jun_25,
                            "time_control": "600",
                            "time_class": "rapid",
                            "white": {"username": "Hero", "rating": 1800},
                            "black": {"username": "Opp6", "rating": 1790},
                        },
                    ]
                },
            )
        return httpx.Response(404)

    stats = {"filtered_out": 0}
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        kept = [
            g
            async for g in iter_chesscom_games_since(
                "Hero",
                "2026-06-01",
                until_date="2026-06-20",
                time_classes=["rapid", "classical"],
                rated_filter="rated",
                min_moves=6,
                color="white",
                stats_out=stats,
                pace_seconds=0.0,
                client=client,
            )
        ]

    assert [g["external_id"] for g in kept] == ["https://www.chess.com/game/live/1"]
    assert stats["filtered_out"] == 4  # bullet, casual, black, short (until_date skipped silently)


async def test_lichess_bulk_params_and_filters(tmp_path: Path):
    set_db_path(tmp_path / "ux_lc.db")
    init_db()
    seen_params: dict[str, str] = {}

    lines = [
        json.dumps({
            "id": "LcKeep1",
            "createdAt": 1781092800000,
            "speed": "rapid",
            "rated": True,
            "pgn": LONG_PGN,
            "players": {"white": {"user": {"name": "Hero"}, "rating": 1850}, "black": {"user": {"name": "Opp"}, "rating": 1840}},
        }),
        json.dumps({
            "id": "LcShort",
            "createdAt": 1781092800000,
            "speed": "rapid",
            "rated": True,
            "pgn": SHORT_PGN,
            "players": {"white": {"user": {"name": "Hero"}, "rating": 1850}, "black": {"user": {"name": "Opp"}, "rating": 1840}},
        }),
    ]

    def handler(request: httpx.Request) -> httpx.Response:
        seen_params.update(dict(request.url.params))
        return httpx.Response(200, text="\n".join(lines) + "\n")

    stats = {"filtered_out": 0}
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        kept = [
            g
            async for g in iter_lichess_games_since(
                "Hero",
                "2026-06-01",
                until_date="2026-06-20",
                time_classes=["rapid", "classical"],
                rated_filter="rated",
                min_moves=6,
                color="white",
                stats_out=stats,
                client=client,
            )
        ]

    assert seen_params["perfType"] == "rapid,classical"
    assert seen_params["rated"] == "true"
    assert "until" in seen_params
    assert [g["external_id"] for g in kept] == ["https://lichess.org/LcKeep1"]
    assert stats["filtered_out"] == 1


def test_library_stats_and_bulk_actions(tmp_path: Path):
    set_db_path(tmp_path / "ux_lib.db")
    with TestClient(app) as client:
        client.put("/api/settings", json={"my_usernames": ["Hero"]})
        with get_conn() as conn:
            conn.executemany(
                """
                INSERT INTO games (
                    id, source, pgn, white, black, result, date, played_at,
                    environment, time_class, status, created_at,
                    white_accuracy, black_accuracy, white_est_fide, black_est_fide,
                    white_blunders, black_blunders, white_brilliants, black_brilliants,
                    is_starred, tags_json
                ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                """,
                [
                    ("b1", "pgn", LONG_PGN, "Hero", "O1", "1-0", "2026-06-01", "2026-06-01T12:00:00Z", "online", "rapid", "completed", "2026-06-01T12:00:00Z", 90.0, 75.0, 2200, 1600, 0, 2, 1, 0, 0, "[]"),
                    ("b2", "pgn", SHORT_PGN, "O2", "Hero", "1-0", "2026-06-02", "2026-06-02T12:00:00Z", "online", "blitz", "completed", "2026-06-02T12:00:00Z", 88.0, 70.0, 2100, 1500, 0, 3, 0, 0, 0, "[]"),
                    ("b3", "pgn", SHORT_PGN, "Hero", "O3", "1/2-1/2", "2026-06-03", "2026-06-03T12:00:00Z", "otb", "classical", "pending", "2026-06-03T12:00:00Z", None, None, None, None, None, None, None, None, 0, "[]"),
                ],
            )

        res = client.get("/api/games").json()
        st = res["stats"]
        assert st["total"] == 3
        assert st["analyzed"] == 2
        assert st["pending"] == 1
        assert st["wins"] == 1 and st["draws"] == 1 and st["losses"] == 1
        assert st["avg_accuracy"] == 80.0
        assert st["avg_fide"] == 1850
        assert st["total_brilliants"] == 1
        assert st["total_blunders"] == 3

        # Bulk update: tag + star + OTB
        u = client.post(
            "/api/games/bulk-update",
            json={"game_ids": ["b1", "b2"], "environment": "otb", "is_starred": True, "add_tag": "study"},
        )
        assert u.status_code == 200 and u.json()["updated"] == 2
        g1 = client.get("/api/games/b1").json()
        assert g1["environment"] == "otb" and g1["is_starred"] is True and "study" in g1["tags"]

        # Export PGN
        ex = client.post("/api/games/export-pgn", json={"game_ids": ["b1", "b3"]})
        assert ex.status_code == 200 and ex.json()["count"] == 2 and "Bb5" in ex.json()["pgn"]

        # Bulk delete
        dl = client.post("/api/games/bulk-delete", json={"game_ids": ["b2", "b3"]})
        assert dl.status_code == 200 and dl.json()["deleted"] == 2
        assert client.get("/api/games").json()["total"] == 1
