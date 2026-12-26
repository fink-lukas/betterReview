"""Phase 2 tests: Server-side Library sorting, filtering, pagination, and analyze-filtered."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from app.db import get_conn, set_db_path
from app.main import app


def _seed_games(client: TestClient) -> list[str]:
    client.put("/api/settings", json={"my_usernames": ["Hero"]})
    rows = [
        # (id, white, black, w_elo, b_elo, res, date, env, eco, plies, status, w_acc, b_acc, w_fide, b_fide, w_bl, b_bl, w_br, b_br, star)
        ("g1", "Hero", "Opp1", 1800, 1900, "1-0", "2026-01-10", "online", "B90", 60, "completed", 91.0, 80.0, 2250, 1800, 0, 2, 1, 0, 1),
        ("g2", "Opp2", "Hero", 2100, 1800, "1-0", "2026-02-15", "otb", "C60", 80, "completed", 94.0, 72.0, 2400, 1550, 0, 3, 0, 0, 0),
        ("g3", "Hero", "Opp3", 1800, 1600, "1/2-1/2", "2026-03-20", "otb", "D35", 100, "completed", 84.0, 83.0, 1950, 1900, 1, 1, 0, 1, 0),
        ("g4", "Opp4", "Hero", 1700, 1800, "0-1", "2026-04-05", "online", "A04", 40, "pending", None, None, None, None, None, None, None, None, 1),
        ("g5", "Hero", "Opp5", 1800, 1750, "1-0", "2026-05-01", "online", "B20", 50, "pending", None, None, None, None, None, None, None, None, 0),
    ]
    with get_conn() as conn:
        for r in rows:
            conn.execute(
                """
                INSERT INTO games (
                    id, source, pgn, white, black, white_elo, black_elo, result, date, played_at,
                    environment, time_class, eco, opening_name, total_plies, status, created_at,
                    white_accuracy, black_accuracy, white_est_fide, black_est_fide,
                    white_blunders, black_blunders, white_brilliants, black_brilliants, is_starred
                ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                """,
                (
                    r[0], "pgn", "1. e4 e5 1-0", r[1], r[2], r[3], r[4], r[5], r[6], f"{r[6]}T12:00:00Z",
                    r[7], "rapid", r[8], f"Opening {r[8]}", r[9], r[10], f"{r[6]}T12:00:00Z",
                    r[11], r[12], r[13], r[14], r[15], r[16], r[17], r[18], r[19],
                ),
            )
    return [r[0] for r in rows]


def test_library_sorting_and_payload_trim(tmp_path: Path):
    set_db_path(tmp_path / "p2_sort.db")
    with TestClient(app) as client:
        _seed_games(client)

        res = client.get("/api/games", params={"sort_by": "played_at", "sort_dir": "desc"}).json()
        assert res["total"] == 5
        assert [g["id"] for g in res["items"]] == ["g5", "g4", "g3", "g2", "g1"]
        for item in res["items"]:
            assert "pgn" not in item
            assert "summary" not in item
            assert "summary_json" not in item

        asc = client.get("/api/games", params={"sort_by": "played_at", "sort_dir": "asc"}).json()
        assert [g["id"] for g in asc["items"]] == ["g1", "g2", "g3", "g4", "g5"]

        by_acc_desc = client.get("/api/games", params={"sort_by": "my_accuracy", "sort_dir": "desc", "status": "completed"}).json()
        assert [g["id"] for g in by_acc_desc["items"]] == ["g1", "g3", "g2"]  # 91, 84, 72

        by_acc_asc = client.get("/api/games", params={"sort_by": "my_accuracy", "sort_dir": "asc", "status": "completed"}).json()
        assert [g["id"] for g in by_acc_asc["items"]] == ["g2", "g3", "g1"]

        by_fide_desc = client.get("/api/games", params={"sort_by": "my_fide", "sort_dir": "desc", "status": "completed"}).json()
        assert [g["id"] for g in by_fide_desc["items"]] == ["g1", "g3", "g2"]  # 2250, 1950, 1550

        by_opp_elo = client.get("/api/games", params={"sort_by": "opponent_elo", "sort_dir": "desc"}).json()
        assert [g["id"] for g in by_opp_elo["items"]] == ["g2", "g1", "g5", "g4", "g3"]  # 2100,1900,1750,1700,1600

        by_plies = client.get("/api/games", params={"sort_by": "total_plies", "sort_dir": "desc"}).json()
        assert [g["id"] for g in by_plies["items"]] == ["g3", "g2", "g1", "g5", "g4"]

        by_bl = client.get("/api/games", params={"sort_by": "my_blunders", "sort_dir": "desc", "status": "completed"}).json()
        assert [g["id"] for g in by_bl["items"]] == ["g2", "g3", "g1"]  # 3, 1, 0

        by_eco = client.get("/api/games", params={"sort_by": "eco", "sort_dir": "asc"}).json()
        assert [g["id"] for g in by_eco["items"]] == ["g4", "g5", "g1", "g2", "g3"]


def test_library_filters_and_pagination(tmp_path: Path):
    set_db_path(tmp_path / "p2_filter.db")
    with TestClient(app) as client:
        _seed_games(client)

        assert [g["id"] for g in client.get("/api/games", params={"environment": "otb"}).json()["items"]] == ["g3", "g2"]
        assert [g["id"] for g in client.get("/api/games", params={"outcome": "win"}).json()["items"]] == ["g5", "g4", "g1"]
        assert [g["id"] for g in client.get("/api/games", params={"outcome": "loss"}).json()["items"]] == ["g2"]
        assert [g["id"] for g in client.get("/api/games", params={"outcome": "draw"}).json()["items"]] == ["g3"]
        assert [g["id"] for g in client.get("/api/games", params={"color": "black"}).json()["items"]] == ["g4", "g2"]
        assert [g["id"] for g in client.get("/api/games", params={"starred": "true"}).json()["items"]] == ["g4", "g1"]
        assert [g["id"] for g in client.get("/api/games", params={"has_brilliant": "true"}).json()["items"]] == ["g3", "g1"]
        assert [g["id"] for g in client.get("/api/games", params={"date_from": "2026-02-01", "date_to": "2026-04-01"}).json()["items"]] == ["g3", "g2"]
        assert [g["id"] for g in client.get("/api/games", params={"eco": "B"}).json()["items"]] == ["g5", "g1"]
        assert [g["id"] for g in client.get("/api/games", params={"min_blunders": 2}).json()["items"]] == ["g2"]
        assert [g["id"] for g in client.get("/api/games", params={"min_acc": 80, "max_acc": 90}).json()["items"]] == ["g3"]

        # Pagination
        p1 = client.get("/api/games", params={"limit": 2, "offset": 0}).json()
        p2 = client.get("/api/games", params={"limit": 2, "offset": 2}).json()
        assert p1["total"] == 5 and len(p1["items"]) == 2
        assert p2["total"] == 5 and len(p2["items"]) == 2
        assert p1["items"][0]["id"] != p2["items"][0]["id"]

        # Analyze filtered (queue pending only, capped to 1)
        af = client.post("/api/games/analyze-filtered", json={"environment": "online", "limit": 1})
        assert af.status_code == 200
        assert af.json()["count"] == 1
