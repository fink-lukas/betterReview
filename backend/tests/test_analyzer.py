"""End-to-end test using real Stockfish 19 via FastAPI TestClient."""

from __future__ import annotations

import time
from pathlib import Path

from fastapi.testclient import TestClient

from app.db import set_db_path
from app.main import app


SHORT_PGN = """[Event "Test Mini Game"]
[Date "2026.12.20"]
[White "TesterW"]
[Black "TesterB"]
[Result "1-0"]
[TimeControl "600+0"]

1. e4 {[%clk 0:09:58]} e5 {[%clk 0:09:58]} 2. Qh5 {[%clk 0:09:52]} Nc6 {[%clk 0:09:55]}
3. Bc4 {[%clk 0:09:49]} Nf6 {[%clk 0:09:40]} 4. Qxf7# {[%clk 0:09:46]} 1-0
"""


def test_full_stockfish_review_pipeline(tmp_path: Path):
    set_db_path(tmp_path / "test_chess.db")
    with TestClient(app) as client:
        health = client.get("/api/health")
        assert health.status_code == 200
        h = health.json()
        assert h["status"] == "ok"
        assert "Stockfish" in h["engine"]["name"]
        assert h["openings_loaded"] > 3000

        imp = client.post(
            "/api/import/pgn",
            json={"pgn": SHORT_PGN, "auto_analyze": True, "preset": "fast"},
        )
        assert imp.status_code == 200
        gid = imp.json()["game_ids"][0]

        # Wait for real Stockfish 19 analysis to finish
        deadline = time.time() + 40
        game_data = None
        while time.time() < deadline:
            r = client.get(f"/api/games/{gid}")
            assert r.status_code == 200
            game_data = r.json()
            if game_data["status"] == "completed":
                break
            assert game_data["status"] != "failed", game_data.get("error_message")
            time.sleep(0.25)

        assert game_data is not None and game_data["status"] == "completed"
        assert len(game_data["plies"]) == 8  # ply 0..7
        assert game_data["plies"][6]["classification"] == "blunder"  # 3... Nf6??
        assert game_data["plies"][7]["san"] == "Qxf7#"
        assert game_data["white_accuracy"] is not None
        assert game_data["black_accuracy"] is not None
        assert game_data["summary"] is not None

        # Evaluate retry move against Stockfish
        fen_before_nf6 = game_data["plies"][5]["fen"]
        ev = client.post(
            "/api/engine/evaluate-move",
            json={"fen": fen_before_nf6, "uci": "g7g6", "depth": 12},
        )
        assert ev.status_code == 200
        assert ev.json()["verdict"] in ("best", "excellent", "good")

        # Insights & blunder drill endpoint
        ins = client.get("/api/insights", params={"player": "TesterB"})
        assert ins.status_code == 200
        id_data = ins.json()
        assert id_data["games_analyzed"] == 1
        assert len(id_data["blunder_drills"]) >= 1

        # Record drill attempt
        drill = id_data["blunder_drills"][0]
        att = client.post(
            f"/api/puzzles/{drill['game_id']}/{drill['ply']}/attempt",
            json={"solved": True},
        )
        assert att.status_code == 200
        assert att.json()["solved"] is True
