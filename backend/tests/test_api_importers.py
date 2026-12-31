"""Tests for API security, settings rollback, importers, export-pgn, delete-batch, endgame hint, and library outcome fallback."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import chess
import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from app import importers, main as main_mod
from app.db import get_conn, get_settings, set_db_path, update_settings
from app.main import TOKEN_MASK, app, engine_manager


def test_path_traversal_blocked(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    dist_dir = tmp_path / "dist"
    dist_dir.mkdir()
    (dist_dir / "index.html").write_text("<html>ok</html>", encoding="utf-8")
    secret = tmp_path / "secret.txt"
    secret.write_text("TOP_SECRET", encoding="utf-8")
    monkeypatch.setattr(main_mod, "FRONTEND_DIST_DIR", dist_dir)

    # Direct coroutine check ensures traversal inside serve_spa raises 404
    with pytest.raises(HTTPException) as exc:
        asyncio.run(main_mod.serve_spa("../secret.txt"))
    assert exc.value.status_code == 404

    with pytest.raises(HTTPException) as exc2:
        asyncio.run(main_mod.serve_spa(str(secret)))
    assert exc2.value.status_code == 404

    set_db_path(tmp_path / "traversal.db")
    with TestClient(app) as client:
        r = client.get("/..%2fsecret.txt")
        assert r.status_code == 404
        assert "TOP_SECRET" not in r.text

        ok = client.get("/some/spa/route")
        assert ok.status_code == 200
        assert "ok" in ok.text


def test_token_masking_and_engine_path_rollback(tmp_path: Path):
    set_db_path(tmp_path / "settings.db")
    with TestClient(app) as client:
        # Initially empty token stays empty
        s0 = client.get("/api/settings").json()
        assert s0["lichess_token"] == ""

        # Store a real token; GET and PUT responses mask it
        put1 = client.put("/api/settings", json={"lichess_token": "lip_super_secret_123"})
        assert put1.status_code == 200
        assert put1.json()["lichess_token"] == TOKEN_MASK
        assert get_settings()["lichess_token"] == "lip_super_secret_123"

        got = client.get("/api/settings").json()
        assert got["lichess_token"] == TOKEN_MASK

        # Sending masked token back preserves the real token in DB
        put2 = client.put("/api/settings", json={"lichess_token": TOKEN_MASK, "board_theme": "green"})
        assert put2.status_code == 200
        assert put2.json()["lichess_token"] == TOKEN_MASK
        assert get_settings()["lichess_token"] == "lip_super_secret_123"
        assert get_settings()["board_theme"] == "green"

        # Verify bad engine_path rolls back engine_manager & leaves DB untouched
        old_path = str(engine_manager.engine_path)
        old_threads = engine_manager.threads
        old_hash = engine_manager.hash_mb
        update_settings({"engine_path": old_path, "threads": old_threads, "hash_mb": old_hash})

        bad_path = str(tmp_path / "does-not-exist-stockfish")

        async def _fail_configure(*, engine_path=None, threads=None, hash_mb=None):
            if engine_path is not None:
                engine_manager.engine_path = Path(engine_path)
            if threads is not None:
                engine_manager.threads = int(threads)
            if hash_mb is not None:
                engine_manager.hash_mb = int(hash_mb)
            raise FileNotFoundError(f"Engine binary not found at {engine_path}")

        with patch.object(engine_manager, "configure", side_effect=_fail_configure):
            bad = client.put(
                "/api/settings",
                json={"engine_path": bad_path, "threads": 7, "hash_mb": 512},
            )
        assert bad.status_code == 400
        assert "Engine configuration failed" in bad.json()["detail"]
        assert str(engine_manager.engine_path) == old_path
        assert engine_manager.threads == old_threads
        assert engine_manager.hash_mb == old_hash
        assert get_settings()["engine_path"] == old_path
        assert get_settings()["threads"] == old_threads
        assert get_settings()["hash_mb"] == old_hash


def test_import_batch_preserves_metadata_and_delete_batch(tmp_path: Path):
    set_db_path(tmp_path / "batch.db")
    with TestClient(app) as client:
        pgn1 = "1. e4 e5 2. Nf3 Nc6 1-0"
        pgn2 = "1. d4 d5 2. c4 e6 0-1"
        r = client.post(
            "/api/import/batch",
            json={
                "auto_analyze": False,
                "games": [
                    {
                        "source": "pgn",
                        "external_id": "meta-1",
                        "pgn": pgn1,
                        "white": "Alice",
                        "black": "Bob",
                        "result": "1-0",
                        "date": "2026.03.14",
                        "played_at": "2026-03-14T18:30:00Z",
                        "event": "Spring Open",
                        "site": "Vienna Club",
                        "round": "4",
                        "termination": "Checkmate",
                        "environment": "otb",
                        "total_plies": 4,
                    },
                    {
                        "source": "pgn",
                        "external_id": "meta-2",
                        "pgn": pgn2,
                        "white": "Cara",
                        "black": "Dan",
                        "result": "0-1",
                        "environment": "online",
                    },
                ],
            },
        )
        assert r.status_code == 200
        gid1, gid2 = r.json()["game_ids"]
        assert r.json()["created"] == 2

        g1 = client.get(f"/api/games/{gid1}").json()
        assert g1["played_at"] == "2026-03-14T18:30:00Z"
        assert g1["event"] == "Spring Open"
        assert g1["site"] == "Vienna Club"
        assert g1["round"] == "4"
        assert g1["termination"] == "Checkmate"
        assert g1["environment"] == "otb"

        with patch.object(main_mod.coordinator, "remove_game") as rm_mock:
            del_res = client.post(
                "/api/games/delete-batch",
                json={"game_ids": [gid1, gid1, "nonexistent-id"]},
            )
        assert del_res.status_code == 200
        assert del_res.json() == {"deleted": 1, "game_ids": [gid1]}
        assert rm_mock.call_count == 2  # gid1 and nonexistent-id (deduplicated)
        assert client.get(f"/api/games/{gid1}").status_code == 404
        assert client.get(f"/api/games/{gid2}").status_code == 200


def test_import_sample_skips_completed_games(tmp_path: Path):
    set_db_path(tmp_path / "sample.db")
    with TestClient(app) as client:
        with patch.object(main_mod.coordinator, "enqueue", new_callable=AsyncMock) as enq:
            r1 = client.post("/api/import/sample", json={"auto_analyze": True})
            assert r1.status_code == 200
            ids = r1.json()["game_ids"]
            assert len(ids) == 2
            assert enq.call_count == 2

            # Mark first sample completed, leave second pending
            with get_conn() as conn:
                conn.execute("UPDATE games SET status = 'completed' WHERE id = ?", (ids[0],))
                conn.execute("UPDATE games SET status = 'pending' WHERE id = ?", (ids[1],))

            enq.reset_mock()
            r2 = client.post("/api/import/sample", json={"auto_analyze": True})
            assert r2.status_code == 200
            assert r2.json()["created"] == 0
            enq.assert_called_once_with(ids[1], preset=None)


def test_export_pgn_annotated_and_404(tmp_path: Path):
    set_db_path(tmp_path / "export.db")
    with TestClient(app) as client:
        assert client.get("/api/games/missing-id/export-pgn").status_code == 404

        pgn = (
            '[Event "Club Match"]\n[Site "Graz"]\n[Date "2026.07.01"]\n'
            '[White "Alpha"]\n[Black "Beta"]\n[Result "1-0"]\n\n'
            "1. e4 e5 2. Qh5 1-0"
        )
        imp = client.post("/api/import/pgn", json={"pgn": pgn, "auto_analyze": False}).json()
        gid = imp["game_ids"][0]

        with get_conn() as conn:
            conn.execute(
                """
                UPDATE games
                SET status='completed', white_accuracy=88.5, black_accuracy=74.2,
                    white_est_fide=2100, black_est_fide=1750
                WHERE id = ?
                """,
                (gid,),
            )
            ply0_pv = json.dumps([{"uci_line": ["e2e4", "e7e5"]}])
            ply2_pv = json.dumps([{"uci_line": ["g1f3", "b8c6", "f1b5", "a7a6"]}])
            b0 = chess.Board()
            b1 = b0.copy(); b1.push_uci("e2e4")
            b2 = b1.copy(); b2.push_uci("e7e5")
            b3 = b2.copy(); b3.push_uci("d1h5")
            conn.executemany(
                """
                INSERT INTO plies (
                    game_id, ply, move_number, side, uci, san, fen, eval_cp, mate_in,
                    best_move_uci, best_move_san, pv_json, classification, comment, clock_seconds
                ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                """,
                [
                    (gid, 0, 0, None, None, None, b0.fen(), 20, None, "e2e4", "e4", ply0_pv, None, None, None),
                    (gid, 1, 1, "white", "e2e4", "e4", b1.fen(), 35, None, "e2e4", "e4", None, "great", "Strong center move", 595.0),
                    (gid, 2, 1, "black", "e7e5", "e5", b2.fen(), 30, 3, "e7e5", "e5", ply2_pv, "brilliant", "Sharp reply", 580.0),
                    (gid, 3, 2, "white", "d1h5", "Qh5", b3.fen(), -120, None, "g1f3", "Nf3", None, "blunder", "Premature queen sortie", 540.0),
                ],
            )

        res = client.get(f"/api/games/{gid}/export-pgn")
        assert res.status_code == 200
        body = res.json()
        out_pgn = body["pgn"]
        assert body["filename"] == "Alpha_vs_Beta_2026-07-01.pgn"
        assert '[Event "Club Match"]' in out_pgn
        assert "White accuracy: 88.5% (est. FIDE 2100)" in out_pgn
        assert "Black accuracy: 74.2% (est. FIDE 1750)" in out_pgn
        assert "[%eval +0.35]" in out_pgn
        assert "[%eval #3]" in out_pgn
        assert "[%clk 0:09:55]" in out_pgn
        assert "$1" in out_pgn  # great
        assert "$3" in out_pgn  # brilliant
        assert "$4" in out_pgn  # blunder
        flat_pgn = " ".join(out_pgn.split())
        assert "( 2. Nf3 Nc6 3. Bb5 a6 )" in flat_pgn


def test_endgame_hint_tablebase_and_stockfish_fallback(tmp_path: Path):
    set_db_path(tmp_path / "hint.db")
    fen = "8/8/8/8/8/4k3/1Q6/4K3 w - - 0 1"
    with TestClient(app) as client:
        assert client.post("/api/studies/endgame/hint", json={"fen": "not-a-fen"}).status_code == 400
        assert client.post("/api/studies/endgame/hint", json={"fen": "8/8/8/8/8/8/8/8 w - - 0 1"}).status_code == 400

        # Tablebase hit path
        with patch.object(
            main_mod,
            "probe_tablebase",
            new_callable=AsyncMock,
            return_value={"available": True, "best_move_uci": "b2e5", "best_move_san": "Qe5+"},
        ):
            r_tb = client.post("/api/studies/endgame/hint", json={"fen": fen})
        assert r_tb.status_code == 200
        assert r_tb.json() == {"best_uci": "b2e5", "best_san": "Qe5+", "source": "tablebase"}

        # Fallback to Stockfish explorer engine
        fake_engine = MagicMock()
        fake_engine.analyse = AsyncMock(return_value={"pv": [chess.Move.from_uci("b2b3")]})
        with (
            patch.object(
                main_mod,
                "probe_tablebase",
                new_callable=AsyncMock,
                return_value={"available": False, "best_move_uci": None, "best_move_san": None},
            ),
            patch.object(
                engine_manager,
                "ensure_explorer",
                new_callable=AsyncMock,
                return_value=fake_engine,
            ),
        ):
            r_sf = client.post("/api/studies/endgame/hint", json={"fen": fen})
        assert r_sf.status_code == 200
        assert r_sf.json() == {"best_uci": "b2b3", "best_san": "Qb3+", "source": "stockfish"}


def test_library_outcome_fallback_without_players(tmp_path: Path):
    set_db_path(tmp_path / "lib_outcome.db")
    with TestClient(app) as client:
        client.put("/api/settings", json={"my_usernames": []})
        with get_conn() as conn:
            for gid, res in [("w1", "1-0"), ("l1", "0-1"), ("d1", "1/2-1/2")]:
                conn.execute(
                    """
                    INSERT INTO games (id, source, pgn, white, black, result, date, played_at, environment, time_class, status, created_at)
                    VALUES (?, 'pgn', '1. e4 e5', 'A', 'B', ?, '2026.01.01', '2026-01-01T00:00:00Z', 'online', 'blitz', 'pending', '2026-01-01T00:00:00Z')
                    """,
                    (gid, res),
                )
        assert [g["id"] for g in client.get("/api/games", params={"outcome": "win"}).json()["items"]] == ["w1"]
        assert [g["id"] for g in client.get("/api/games", params={"outcome": "loss"}).json()["items"]] == ["l1"]
        assert [g["id"] for g in client.get("/api/games", params={"outcome": "draw"}).json()["items"]] == ["d1"]


def test_chesscom_12_archives_and_lichess_correspondence_token(tmp_path: Path):
    archives = [f"https://api.chess.com/pub/player/u/games/2025/{m:02d}" for m in range(1, 16)]
    requested_urls: list[str] = []

    class FakeResp:
        def __init__(self, status_code: int, json_data=None, text: str = ""):
            self.status_code = status_code
            self._json = json_data or {}
            self.text = text

        def json(self):
            return self._json

        def raise_for_status(self):
            if self.status_code >= 400:
                raise RuntimeError(f"HTTP {self.status_code}")

    class FakeClientCC:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def get(self, url, params=None):
            requested_urls.append(url)
            if url.endswith("/archives"):
                return FakeResp(200, {"archives": archives})
            return FakeResp(200, {"games": []})

    with patch.object(importers.httpx, "AsyncClient", FakeClientCC):
        asyncio.run(importers.fetch_chesscom_games("u", limit=10))
    fetched_months = [u for u in requested_urls if not u.endswith("/archives")]
    assert fetched_months == list(reversed(archives[-12:]))

    captured_init: dict = {}
    captured_params: dict = {}

    class FakeClientLichess:
        def __init__(self, *args, **kwargs):
            captured_init.update(kwargs)

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def get(self, url, params=None):
            captured_params.update(params or {})
            return FakeResp(200, text="")

    with patch.object(importers.httpx, "AsyncClient", FakeClientLichess):
        asyncio.run(importers.fetch_lichess_games("u", limit=5, token="my-secret-tok"))
    assert "correspondence" in captured_params["perfType"].split(",")
    assert captured_init["headers"]["Authorization"] == "Bearer my-secret-tok"

    # preview_lichess passes stored token
    set_db_path(tmp_path / "lichess_tok.db")
    with TestClient(app) as client:
        update_settings({"lichess_token": "stored-tok"})
        with patch.object(main_mod, "fetch_lichess_games", new_callable=AsyncMock, return_value=[]) as fl:
            r = client.get("/api/import/lichess/someuser?limit=5")
        assert r.status_code == 200
        fl.assert_called_once_with("someuser", limit=5, token="stored-tok")


def test_ws_explore_hardening(tmp_path: Path):
    set_db_path(tmp_path / "ws.db")
    seen_multipv: list[int] = []

    async def fake_stream(fen: str, *, multipv: int = 3, max_depth: int = 28):
        seen_multipv.append(multipv)
        yield {"fen": fen, "depth": 1, "lines": []}

    with TestClient(app) as client:
        with patch.object(engine_manager, "stream_position", side_effect=fake_stream):
            with client.websocket_connect("/ws/explore") as ws:
                ws.send_json(["not", "a", "dict"])
                err1 = ws.receive_json()
                assert "error" in err1

                ws.send_json({"fen": chess.STARTING_FEN, "multipv": "abc"})
                err2 = ws.receive_json()
                assert "error" in err2 and err2["fen"] == chess.STARTING_FEN

                ws.send_json({"fen": chess.STARTING_FEN, "multipv": 99})
                snap = ws.receive_json()
                assert snap["fen"] == chess.STARTING_FEN
                assert seen_multipv[-1] == 5

                ws.send_json({"fen": chess.STARTING_FEN, "multipv": 0})
                snap2 = ws.receive_json()
                assert snap2["fen"] == chess.STARTING_FEN
                assert seen_multipv[-1] == 1
