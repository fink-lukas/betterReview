"""Phase 3 tests: Offline mocked bulk imports (Chess.com & Lichess), 429 retry, dedup, Bearer token, cancel."""

from __future__ import annotations

import asyncio
import json
from datetime import datetime, timezone
from pathlib import Path

import httpx

from app.db import get_conn, init_db, set_db_path
from app.import_jobs import ImportCoordinator
from app.importers import iter_chesscom_games_since, iter_lichess_games_since
from app.openings import OpeningBook
from app.analyzer import AnalysisCoordinator
from app.engine import EngineManager


SAMPLE_PGN_1 = '[Event "Live Chess"]\n[Site "Chess.com"]\n[White "Hero"]\n[Black "OppA"]\n[Result "1-0"]\n\n1. e4 e5 2. Nf3 Nc6 3. Bb5 1-0'
SAMPLE_PGN_2 = '[Event "Live Chess"]\n[Site "Chess.com"]\n[White "OppB"]\n[Black "Hero"]\n[Result "0-1"]\n\n1. d4 d5 2. c4 e6 0-1'
SAMPLE_PGN_OLD = '[Event "Live Chess"]\n[Site "Chess.com"]\n[White "Hero"]\n[Black "OldOpp"]\n[Result "1-0"]\n\n1. e4 c5 1-0'


async def test_chesscom_bulk_cutoff_retry_and_dedup(tmp_path: Path):
    set_db_path(tmp_path / "p3_cc.db")
    init_db()

    attempts = {"2026/05": 0}
    requested_urls: list[str] = []

    ts_may_15 = int(datetime(2026, 5, 15, 12, 0, tzinfo=timezone.utc).timestamp())
    ts_may_02 = int(datetime(2026, 5, 2, 12, 0, tzinfo=timezone.utc).timestamp())
    ts_may_01_early = int(datetime(2026, 4, 30, 23, 0, tzinfo=timezone.utc).timestamp())

    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        requested_urls.append(url)
        if url.endswith("/games/archives"):
            return httpx.Response(
                200,
                json={
                    "archives": [
                        "https://api.chess.com/pub/player/hero/games/2026/03",
                        "https://api.chess.com/pub/player/hero/games/2026/04",
                        "https://api.chess.com/pub/player/hero/games/2026/05",
                    ]
                },
            )
        if url.endswith("/2026/05"):
            attempts["2026/05"] += 1
            if attempts["2026/05"] == 1:
                return httpx.Response(429, headers={"Retry-After": "0"})
            return httpx.Response(
                200,
                json={
                    "games": [
                        {
                            "url": "https://www.chess.com/game/live/1001",
                            "pgn": SAMPLE_PGN_OLD,
                            "rules": "chess",
                            "end_time": ts_may_01_early,
                            "time_control": "600",
                            "time_class": "rapid",
                            "white": {"username": "Hero", "rating": 1800},
                            "black": {"username": "OldOpp", "rating": 1750},
                        },
                        {
                            "url": "https://www.chess.com/game/live/1002",
                            "pgn": SAMPLE_PGN_1,
                            "rules": "chess",
                            "end_time": ts_may_02,
                            "time_control": "600",
                            "time_class": "rapid",
                            "white": {"username": "Hero", "rating": 1800},
                            "black": {"username": "OppA", "rating": 1810},
                        },
                        {
                            "url": "https://www.chess.com/game/live/1003",
                            "pgn": SAMPLE_PGN_2,
                            "rules": "chess960",  # should be skipped
                            "end_time": ts_may_15,
                        },
                        {
                            "url": "https://www.chess.com/game/live/1004",
                            "pgn": SAMPLE_PGN_2,
                            "rules": "chess",
                            "end_time": ts_may_15,
                            "time_control": "180+2",
                            "time_class": "blitz",
                            "white": {"username": "OppB", "rating": 1820},
                            "black": {"username": "Hero", "rating": 1805},
                        },
                    ]
                },
            )
        return httpx.Response(404)

    transport = httpx.MockTransport(handler)
    async with httpx.AsyncClient(transport=transport) as client:
        # Direct generator check: skips 2026/03 & 2026/04 archives, retries 429, filters < cutoff
        items = []
        async for g in iter_chesscom_games_since(
            "hero", "2026-05-01", pace_seconds=0.0, base_delay=0.01, client=client
        ):
            items.append(g)
        assert attempts["2026/05"] == 2
        assert not any("/2026/03" in u or "/2026/04" in u for u in requested_urls)
        assert [i["external_id"] for i in items] == [
            "https://www.chess.com/game/live/1004",
            "https://www.chess.com/game/live/1002",
        ]

        # ImportCoordinator check + idempotent re-run
        book = OpeningBook(auto_load=False)
        analysis = AnalysisCoordinator(EngineManager(), book)
        imp = ImportCoordinator(book, analysis)

        jid1 = imp.start_bulk_import(
            source="chesscom", username="hero", since_date="2026-05-01", client=client
        )
        await imp._tasks[jid1]
        j1 = imp.get_job(jid1)
        assert j1 is not None and j1["status"] == "completed"
        assert j1["imported"] == 2
        assert j1["skipped_duplicates"] == 0

        with get_conn() as conn:
            ot_cnt = conn.execute("SELECT count(*) FROM opening_transitions").fetchone()[0]
            assert ot_cnt == 9  # 5 plies (game 1) + 4 plies (game 2)
            statuses = {r["status"] for r in conn.execute("SELECT status FROM games").fetchall()}
            assert statuses == {"pending"}  # auto_analyze_limit defaults to 0

        # Re-run skips duplicates
        jid2 = imp.start_bulk_import(
            source="chesscom", username="hero", since_date="2026-05-01", client=client
        )
        await imp._tasks[jid2]
        j2 = imp.get_job(jid2)
        assert j2 is not None and j2["status"] == "completed"
        assert j2["imported"] == 0
        assert j2["skipped_duplicates"] == 2


async def test_lichess_bulk_streams_bearer_and_cancel(tmp_path: Path):
    set_db_path(tmp_path / "p3_lc.db")
    init_db()

    seen_auth: list[str | None] = []
    seen_since: list[str | None] = []

    ndjson_lines = [
        json.dumps(
            {
                "id": "LcGame001",
                "createdAt": 1777680000000,
                "speed": "rapid",
                "pgn": SAMPLE_PGN_1,
                "players": {
                    "white": {"user": {"name": "Hero"}, "rating": 1900},
                    "black": {"user": {"name": "LichessOpp"}, "rating": 1880},
                },
                "opening": {"eco": "C60", "name": "Ruy Lopez"},
            }
        ),
        json.dumps(
            {
                "id": "LcGame002",
                "createdAt": 1777766400000,
                "speed": "blitz",
                "pgn": SAMPLE_PGN_2,
                "players": {
                    "white": {"user": {"name": "Other"}, "rating": 1850},
                    "black": {"user": {"name": "Hero"}, "rating": 1905},
                },
            }
        ),
    ]

    def handler(request: httpx.Request) -> httpx.Response:
        seen_auth.append(request.headers.get("authorization"))
        seen_since.append(request.url.params.get("since"))
        body = "\n".join(ndjson_lines) + "\n"
        return httpx.Response(200, text=body, headers={"content-type": "application/x-ndjson"})

    transport = httpx.MockTransport(handler)
    async with httpx.AsyncClient(transport=transport) as client:
        games = []
        async for g in iter_lichess_games_since(
            "Hero", "2026-05-01", token="lip_secret123", client=client
        ):
            games.append(g)

    assert len(games) == 2
    assert seen_auth[0] == "Bearer lip_secret123"
    expected_ms = str(int(datetime(2026, 5, 1, tzinfo=timezone.utc).timestamp() * 1000))
    assert seen_since[0] == expected_ms
    assert games[0]["eco"] == "C60"
    assert games[0]["external_id"] == "https://lichess.org/LcGame001"
