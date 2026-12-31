"""PGN parser, Chess.com / Lichess importers, and bundled sample games."""

from __future__ import annotations

import asyncio
import hashlib
import io
import json
import re
from collections.abc import AsyncIterator
from datetime import datetime, timezone
from typing import Any

import chess.pgn
import httpx

USER_AGENT = "ChessReviewLocal/1.0 (local-analysis-app)"
_CLK_RE = re.compile(r"\[%clk\s+(\d+):(\d+):(\d+(?:\.\d+)?)\]")
_ONLINE_MARKERS = ("chess.com", "lichess.org", "lichess", "chess24", "icc", "fics", "playchess")
_DATE_RE = re.compile(r"^(\d{4})[.\-/](\d{2})[.\-/](\d{2})$")
_TIME_RE = re.compile(r"^(\d{2}):(\d{2}):(\d{2})")
_SPECIFIC_GAME_URL_RE = re.compile(
    r"^https?://(?:www\.)?(?:lichess\.org/[A-Za-z0-9]{8,12}(?:/.*)?$|chess\.com/(?:game/(?:live|daily)/|live/game/|daily/game/)\d+)"
)


def normalize_played_at(
    date_str: str | None,
    time_str: str | None = None,
    fallback_iso: str | None = None,
) -> str | None:
    """Normalize PGN date/time headers into UTC ISO string YYYY-MM-DDTHH:MM:SSZ."""
    raw_date = (date_str or "").strip()
    m_date = _DATE_RE.match(raw_date)
    if not m_date:
        return fallback_iso
    year, month, day = int(m_date.group(1)), int(m_date.group(2)), int(m_date.group(3))
    hour, minute, second = 0, 0, 0
    if time_str:
        m_time = _TIME_RE.match(time_str.strip())
        if m_time:
            hour, minute, second = int(m_time.group(1)), int(m_time.group(2)), int(m_time.group(3))
    try:
        dt = datetime(year, month, day, hour, minute, second, tzinfo=timezone.utc)
        return dt.strftime("%Y-%m-%dT%H:%M:%SZ")
    except ValueError:
        return fallback_iso


def detect_environment(
    source: str,
    site: str | None = None,
    event: str | None = None,
    link: str | None = None,
) -> str:
    """Auto-detect 'online' vs 'otb' environment from source and PGN headers."""
    if source in ("chesscom", "lichess"):
        return "online"
    hay = f"{site or ''} {event or ''} {link or ''}".lower()
    if any(marker in hay for marker in _ONLINE_MARKERS):
        return "online"
    return "otb"


def _extract_pgn_external_id(
    headers: Any,
    white: str,
    black: str,
    date: str,
    result: str,
    moves: list[chess.Move],
) -> str:
    for key in ("Link", "Site"):
        val = (headers.get(key) or "").strip()
        if val and _SPECIFIC_GAME_URL_RE.match(val):
            return val
    uci_seq = " ".join(m.uci() for m in moves)
    fingerprint_src = f"{white.strip().lower()}|{black.strip().lower()}|{date.strip()}|{result.strip()}|{uci_seq}"
    digest = hashlib.sha256(fingerprint_src.encode("utf-8")).hexdigest()[:24]
    return f"pgn:{digest}"


def parse_clock_seconds(comment: str) -> float | None:
    if not comment:
        return None
    m = _CLK_RE.search(comment)
    if not m:
        return None
    hours, minutes, seconds = int(m.group(1)), int(m.group(2)), float(m.group(3))
    return round(hours * 3600 + minutes * 60 + seconds, 1)


def parse_time_control(tc: str | None) -> tuple[str, int]:
    """Return (time_class, increment_seconds)."""
    if not tc or tc in ("-", "?"):
        return ("unknown", 0)
    raw = tc.strip()

    # Multi-stage OTB controls like "40/5400+30:1800+30"
    if ":" in raw:
        first_stage = raw.split(":", 1)[0].strip()
        inc = 0
        if "+" in first_stage:
            _, inc_str = first_stage.rsplit("+", 1)
            try:
                inc = int(inc_str)
            except ValueError:
                inc = 0
        return ("classical", inc)

    # Single-stage "moves/seconds[+inc]" (e.g. Chess.com daily "1/259200" or OTB "40/5400+30")
    if "/" in raw:
        inc = 0
        core = raw
        if "+" in raw:
            core, inc_str = raw.rsplit("+", 1)
            try:
                inc = int(inc_str)
            except ValueError:
                inc = 0
        moves_str, secs_str = core.split("/", 1)
        try:
            moves = int(moves_str)
            secs = int(secs_str)
        except ValueError:
            return ("classical", inc)
        if moves == 1 and secs >= 86400:
            return ("correspondence", 0)
        return ("classical", inc)

    parts = raw.split("+")
    try:
        base = int(parts[0])
        inc = int(parts[1]) if len(parts) > 1 else 0
    except ValueError:
        return ("unknown", 0)
    est_total = base + 40 * inc
    if est_total < 180:
        return ("bullet", inc)
    if est_total < 480:
        return ("blitz", inc)
    if est_total < 1500:
        return ("rapid", inc)
    return ("classical", inc)


def _safe_int(value: str | None) -> int | None:
    if not value:
        return None
    try:
        return int(value)
    except ValueError:
        return None


def parse_pgn_text(pgn_text: str) -> list[dict[str, Any]]:
    """Parse one or more PGN games from raw text."""
    games: list[dict[str, Any]] = []
    stream = io.StringIO(pgn_text.strip())
    while True:
        game = chess.pgn.read_game(stream)
        if game is None:
            break
        moves = list(game.mainline_moves())
        if not moves:
            continue
        headers = game.headers
        tc_raw = headers.get("TimeControl")
        tc_class, _ = parse_time_control(tc_raw)
        exporter = chess.pgn.StringExporter(headers=True, variations=False, comments=True)
        normalized_pgn = game.accept(exporter)
        white = headers.get("White") or "White"
        black = headers.get("Black") or "Black"
        result = headers.get("Result") or "*"
        date = headers.get("UTCDate") or headers.get("Date") or ""
        time_str = headers.get("UTCTime") or headers.get("StartTime") or None
        played_at = normalize_played_at(date, time_str)
        event = headers.get("Event") or None
        site = headers.get("Site") or None
        round_str = headers.get("Round") or None
        termination = headers.get("Termination") or None
        link = headers.get("Link") or None
        env = detect_environment("pgn", site=site, event=event, link=link)
        ext_id = _extract_pgn_external_id(headers, white, black, date, result, moves)
        games.append(
            {
                "pgn": normalized_pgn,
                "white": white,
                "black": black,
                "white_elo": _safe_int(headers.get("WhiteElo")),
                "black_elo": _safe_int(headers.get("BlackElo")),
                "result": result,
                "date": date,
                "played_at": played_at,
                "event": event,
                "site": site,
                "round": round_str,
                "termination": termination,
                "environment": env,
                "time_control": tc_raw or "",
                "time_class": tc_class,
                "eco": headers.get("ECO") or None,
                "opening_name": headers.get("Opening") or None,
                "total_plies": len(moves),
                "external_id": ext_id,
            }
        )
    return games


async def fetch_chesscom_games(username: str, limit: int = 30) -> list[dict[str, Any]]:
    """Fetch recent games from Chess.com public API."""
    clean_user = username.strip().lower()
    if not clean_user:
        return []

    headers = {"User-Agent": USER_AGENT}
    collected: list[dict[str, Any]] = []
    async with httpx.AsyncClient(headers=headers, timeout=20.0) as client:
        arch_resp = await client.get(
            f"https://api.chess.com/pub/player/{clean_user}/games/archives"
        )
        if arch_resp.status_code == 404:
            raise ValueError(f"Chess.com player '{username}' not found.")
        arch_resp.raise_for_status()
        archives: list[str] = arch_resp.json().get("archives", [])

        # Fetch newest archives first until we have `limit` games
        for url in reversed(archives[-12:]):
            resp = await client.get(url)
            if resp.status_code != 200:
                continue
            month_games: list[dict[str, Any]] = resp.json().get("games", [])
            for g in reversed(month_games):
                pgn_str = g.get("pgn")
                if not pgn_str or g.get("rules", "chess") != "chess":
                    continue
                white = g.get("white") or {}
                black = g.get("black") or {}
                tc_raw = str(g.get("time_control") or "")
                tc_class = g.get("time_class") or parse_time_control(tc_raw)[0]
                parsed = parse_pgn_text(pgn_str)
                if not parsed:
                    continue
                item = parsed[0]
                item["source"] = "chesscom"
                item["environment"] = "online"
                item["external_id"] = g.get("url") or item.get("external_id")
                end_ts = g.get("end_time")
                if end_ts:
                    dt = datetime.fromtimestamp(int(end_ts), tz=timezone.utc)
                    item["played_at"] = dt.strftime("%Y-%m-%dT%H:%M:%SZ")
                    item["date"] = dt.strftime("%Y.%m.%d")
                item["white"] = white.get("username") or item["white"]
                item["black"] = black.get("username") or item["black"]
                item["white_elo"] = white.get("rating") or item["white_elo"]
                item["black_elo"] = black.get("rating") or item["black_elo"]
                item["time_class"] = tc_class
                item["time_control"] = tc_raw or item["time_control"]
                collected.append(item)
                if len(collected) >= limit:
                    return collected
    return collected


async def fetch_lichess_games(
    username: str, limit: int = 30, token: str = ""
) -> list[dict[str, Any]]:
    """Fetch recent games from Lichess public API (NDJSON)."""
    clean_user = username.strip()
    if not clean_user:
        return []

    url = f"https://lichess.org/api/games/user/{clean_user}"
    params = {
        "max": str(max(1, min(100, limit))),
        "clocks": "true",
        "opening": "true",
        "pgnInJson": "true",
        "perfType": "ultraBullet,bullet,blitz,rapid,classical,correspondence",
    }
    headers = {"User-Agent": USER_AGENT, "Accept": "application/x-ndjson"}
    if token and token.strip():
        headers["Authorization"] = f"Bearer {token.strip()}"
    collected: list[dict[str, Any]] = []
    async with httpx.AsyncClient(headers=headers, timeout=25.0) as client:
        resp = await client.get(url, params=params)
        if resp.status_code == 404:
            raise ValueError(f"Lichess player '{username}' not found.")
        resp.raise_for_status()
        for line in resp.text.splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                data = json.loads(line)
            except json.JSONDecodeError:
                continue
            pgn_str = data.get("pgn")
            if not pgn_str:
                continue
            parsed = parse_pgn_text(pgn_str)
            if not parsed:
                continue
            item = parsed[0]
            players = data.get("players") or {}
            w_p = players.get("white") or {}
            b_p = players.get("black") or {}
            w_user = (w_p.get("user") or {}).get("name")
            b_user = (b_p.get("user") or {}).get("name")
            item["source"] = "lichess"
            item["environment"] = "online"
            item["external_id"] = f"https://lichess.org/{data.get('id')}" if data.get("id") else item.get("external_id")
            created_ms = data.get("createdAt")
            if created_ms:
                dt = datetime.fromtimestamp(int(created_ms) / 1000.0, tz=timezone.utc)
                item["played_at"] = dt.strftime("%Y-%m-%dT%H:%M:%SZ")
                item["date"] = dt.strftime("%Y.%m.%d")
            item["white"] = w_user or item["white"]
            item["black"] = b_user or item["black"]
            item["white_elo"] = w_p.get("rating") or item["white_elo"]
            item["black_elo"] = b_p.get("rating") or item["black_elo"]
            item["time_class"] = data.get("speed") or item["time_class"]
            opening = data.get("opening") or {}
            if opening.get("eco"):
                item["eco"] = opening["eco"]
            if opening.get("name"):
                item["opening_name"] = opening["name"]
            collected.append(item)
    return collected


def _parse_since_date(since_date: str | None) -> datetime | None:
    if not since_date or not since_date.strip():
        return None
    s = since_date.strip().replace(".", "-")
    try:
        dt = datetime.strptime(s[:10], "%Y-%m-%d").replace(tzinfo=timezone.utc)
        return dt
    except ValueError as exc:
        raise ValueError(f"Invalid since_date '{since_date}' (expected YYYY-MM-DD).") from exc


async def _get_with_retry(
    client: httpx.AsyncClient,
    url: str,
    *,
    max_retries: int = 4,
    base_delay: float = 0.25,
    params: dict[str, Any] | None = None,
) -> httpx.Response:
    last_exc: Exception | None = None
    for attempt in range(max_retries + 1):
        try:
            resp = await client.get(url, params=params)
        except httpx.HTTPError as exc:
            last_exc = exc
            if attempt >= max_retries:
                raise
            await asyncio.sleep(base_delay * (2 ** attempt))
            continue
        if resp.status_code == 429 or 500 <= resp.status_code < 600:
            if attempt >= max_retries:
                return resp
            retry_after = resp.headers.get("Retry-After")
            delay = base_delay * (2 ** attempt)
            if retry_after:
                try:
                    delay = max(delay, min(5.0, float(retry_after)))
                except ValueError:
                    pass
            await asyncio.sleep(delay)
            continue
        return resp
    if last_exc:
        raise last_exc
    raise RuntimeError(f"Failed to fetch {url}")


def _parse_until_date(until_date: str | None) -> datetime | None:
    if not until_date or not until_date.strip():
        return None
    s = until_date.strip().replace(".", "-")
    try:
        dt = datetime.strptime(s[:10], "%Y-%m-%d").replace(
            hour=23, minute=59, second=59, tzinfo=timezone.utc
        )
        return dt
    except ValueError as exc:
        raise ValueError(f"Invalid until_date '{until_date}' (expected YYYY-MM-DD).") from exc


def _normalize_time_classes(time_classes: list[str] | None) -> set[str] | None:
    if not time_classes:
        return None
    cleaned = {tc.strip().lower() for tc in time_classes if tc and tc.strip()}
    return cleaned or None


def _lichess_perf_types(time_classes: set[str] | None) -> str:
    default_perfs = "ultraBullet,bullet,blitz,rapid,classical,correspondence"
    if not time_classes:
        return default_perfs
    mapping = {
        "bullet": ["ultraBullet", "bullet"],
        "blitz": ["blitz"],
        "rapid": ["rapid"],
        "classical": ["classical"],
        "correspondence": ["correspondence"],
    }
    chosen: list[str] = []
    for tc in ("bullet", "blitz", "rapid", "classical", "correspondence"):
        if tc in time_classes:
            chosen.extend(mapping[tc])
    return ",".join(chosen) if chosen else default_perfs


def _matches_user_color(white: str, black: str, username: str, color: str) -> bool:
    if color not in ("white", "black"):
        return True
    u = username.strip().lower()
    if color == "white":
        return (white or "").strip().lower() == u
    return (black or "").strip().lower() == u


async def iter_chesscom_games_since(
    username: str,
    since_date: str | None = None,
    *,
    until_date: str | None = None,
    time_classes: list[str] | None = None,
    rated_filter: str = "all",
    min_moves: int = 0,
    color: str = "both",
    stats_out: dict[str, int] | None = None,
    pace_seconds: float = 0.15,
    max_retries: int = 4,
    base_delay: float = 0.25,
    client: httpx.AsyncClient | None = None,
) -> AsyncIterator[dict[str, Any]]:
    """Yield Chess.com games newest-first with date range and exclusion filters."""
    clean_user = username.strip().lower()
    if not clean_user:
        return

    cutoff_dt = _parse_since_date(since_date)
    until_dt = _parse_until_date(until_date)
    cutoff_epoch = int(cutoff_dt.timestamp()) if cutoff_dt else 0
    until_epoch = int(until_dt.timestamp()) if until_dt else None
    cutoff_ym = (cutoff_dt.year, cutoff_dt.month) if cutoff_dt else None
    until_ym = (until_dt.year, until_dt.month) if until_dt else None
    allowed_tcs = _normalize_time_classes(time_classes)
    min_plies = max(0, int(min_moves)) * 2

    def _bump_filtered() -> None:
        if stats_out is not None:
            stats_out["filtered_out"] = stats_out.get("filtered_out", 0) + 1

    owns_client = client is None
    if owns_client:
        client = httpx.AsyncClient(headers={"User-Agent": USER_AGENT}, timeout=30.0)
    assert client is not None

    try:
        arch_resp = await _get_with_retry(
            client,
            f"https://api.chess.com/pub/player/{clean_user}/games/archives",
            max_retries=max_retries,
            base_delay=base_delay,
        )
        if arch_resp.status_code == 404:
            raise ValueError(f"Chess.com player '{username}' not found.")
        arch_resp.raise_for_status()
        archives: list[str] = arch_resp.json().get("archives", [])

        # Filter archive URLs ending in /YYYY/MM
        ym_re = re.compile(r"/(\d{4})/(\d{2})$")
        selected: list[str] = []
        for url in archives:
            m = ym_re.search(url.rstrip("/"))
            if m:
                ym = (int(m.group(1)), int(m.group(2)))
                if cutoff_ym is not None and ym < cutoff_ym:
                    continue
                if until_ym is not None and ym > until_ym:
                    continue
            selected.append(url)

        for idx, url in enumerate(reversed(selected)):
            if idx > 0 and pace_seconds > 0:
                await asyncio.sleep(pace_seconds)
            resp = await _get_with_retry(
                client, url, max_retries=max_retries, base_delay=base_delay
            )
            if resp.status_code == 404:
                continue
            resp.raise_for_status()
            month_games: list[dict[str, Any]] = resp.json().get("games", [])
            for g in reversed(month_games):
                pgn_str = g.get("pgn")
                if not pgn_str or g.get("rules", "chess") != "chess":
                    continue
                end_ts = g.get("end_time")
                if end_ts is not None and int(end_ts) < cutoff_epoch:
                    continue
                if until_epoch is not None and end_ts is not None and int(end_ts) > until_epoch:
                    continue

                tc_raw = str(g.get("time_control") or "")
                tc_class = (g.get("time_class") or parse_time_control(tc_raw)[0]).lower()
                if tc_class == "daily":
                    tc_class = "correspondence"
                if allowed_tcs is not None and tc_class not in allowed_tcs:
                    _bump_filtered()
                    continue

                if rated_filter == "rated" and not g.get("rated", False):
                    _bump_filtered()
                    continue
                if rated_filter == "casual" and g.get("rated", False):
                    _bump_filtered()
                    continue

                white = g.get("white") or {}
                black = g.get("black") or {}
                w_name = white.get("username") or ""
                b_name = black.get("username") or ""
                if not _matches_user_color(w_name, b_name, username, color):
                    _bump_filtered()
                    continue

                parsed = parse_pgn_text(pgn_str)
                if not parsed:
                    continue
                item = parsed[0]
                if min_plies > 0 and int(item.get("total_plies") or 0) < min_plies:
                    _bump_filtered()
                    continue
                item["source"] = "chesscom"
                item["environment"] = "online"
                item["external_id"] = g.get("url") or item.get("external_id")
                if end_ts:
                    dt = datetime.fromtimestamp(int(end_ts), tz=timezone.utc)
                    item["played_at"] = dt.strftime("%Y-%m-%dT%H:%M:%SZ")
                    item["date"] = dt.strftime("%Y.%m.%d")
                item["white"] = w_name or item["white"]
                item["black"] = b_name or item["black"]
                item["white_elo"] = white.get("rating") or item["white_elo"]
                item["black_elo"] = black.get("rating") or item["black_elo"]
                item["time_class"] = tc_class
                item["time_control"] = tc_raw or item["time_control"]
                yield item
    finally:
        if owns_client:
            await client.aclose()


async def iter_lichess_games_since(
    username: str,
    since_date: str | None = None,
    *,
    until_date: str | None = None,
    time_classes: list[str] | None = None,
    rated_filter: str = "all",
    min_moves: int = 0,
    color: str = "both",
    stats_out: dict[str, int] | None = None,
    token: str = "",
    max_games: int | None = None,
    max_retries: int = 4,
    base_delay: float = 0.25,
    client: httpx.AsyncClient | None = None,
) -> AsyncIterator[dict[str, Any]]:
    """Stream Lichess games as NDJSON with date range and exclusion filters."""
    clean_user = username.strip()
    if not clean_user:
        return

    cutoff_dt = _parse_since_date(since_date)
    until_dt = _parse_until_date(until_date)
    allowed_tcs = _normalize_time_classes(time_classes)
    min_plies = max(0, int(min_moves)) * 2

    def _bump_filtered() -> None:
        if stats_out is not None:
            stats_out["filtered_out"] = stats_out.get("filtered_out", 0) + 1

    params: dict[str, str] = {
        "clocks": "true",
        "opening": "true",
        "pgnInJson": "true",
        "perfType": _lichess_perf_types(allowed_tcs),
    }
    if cutoff_dt is not None:
        params["since"] = str(int(cutoff_dt.timestamp() * 1000))
    if until_dt is not None:
        params["until"] = str(int(until_dt.timestamp() * 1000))
    if rated_filter == "rated":
        params["rated"] = "true"
    elif rated_filter == "casual":
        params["rated"] = "false"
    if max_games is not None and max_games > 0:
        params["max"] = str(int(max_games))

    headers = {"User-Agent": USER_AGENT, "Accept": "application/x-ndjson"}
    if token and token.strip():
        headers["Authorization"] = f"Bearer {token.strip()}"

    url = f"https://lichess.org/api/games/user/{clean_user}"
    owns_client = client is None
    if owns_client:
        client = httpx.AsyncClient(headers=headers, timeout=60.0)
    assert client is not None

    try:
        for attempt in range(max_retries + 1):
            async with client.stream("GET", url, params=params, headers=headers) as resp:
                if resp.status_code == 404:
                    raise ValueError(f"Lichess player '{username}' not found.")
                if resp.status_code == 401:
                    raise ValueError("Lichess API token rejected (401 Unauthorized).")
                if resp.status_code == 429 or 500 <= resp.status_code < 600:
                    if attempt >= max_retries:
                        resp.raise_for_status()
                    await asyncio.sleep(base_delay * (2 ** attempt))
                    continue
                resp.raise_for_status()

                async for line in resp.aiter_lines():
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        data = json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    pgn_str = data.get("pgn")
                    if not pgn_str:
                        continue

                    speed = str(data.get("speed") or "").lower()
                    if speed == "ultrabullet":
                        speed = "bullet"
                    if allowed_tcs is not None and speed and speed not in allowed_tcs:
                        _bump_filtered()
                        continue

                    if rated_filter == "rated" and data.get("rated") is False:
                        _bump_filtered()
                        continue
                    if rated_filter == "casual" and data.get("rated") is True:
                        _bump_filtered()
                        continue

                    players = data.get("players") or {}
                    w_p = players.get("white") or {}
                    b_p = players.get("black") or {}
                    w_user = (w_p.get("user") or {}).get("name") or ""
                    b_user = (b_p.get("user") or {}).get("name") or ""
                    if not _matches_user_color(w_user, b_user, username, color):
                        _bump_filtered()
                        continue

                    parsed = parse_pgn_text(pgn_str)
                    if not parsed:
                        continue
                    item = parsed[0]
                    if min_plies > 0 and int(item.get("total_plies") or 0) < min_plies:
                        _bump_filtered()
                        continue
                    item["source"] = "lichess"
                    item["environment"] = "online"
                    item["external_id"] = (
                        f"https://lichess.org/{data.get('id')}"
                        if data.get("id")
                        else item.get("external_id")
                    )
                    created_ms = data.get("createdAt")
                    if created_ms:
                        dt = datetime.fromtimestamp(int(created_ms) / 1000.0, tz=timezone.utc)
                        item["played_at"] = dt.strftime("%Y-%m-%dT%H:%M:%SZ")
                        item["date"] = dt.strftime("%Y.%m.%d")
                    item["white"] = w_user or item["white"]
                    item["black"] = b_user or item["black"]
                    item["white_elo"] = w_p.get("rating") or item["white_elo"]
                    item["black_elo"] = b_p.get("rating") or item["black_elo"]
                    item["time_class"] = speed or item["time_class"]
                    opening = data.get("opening") or {}
                    if opening.get("eco"):
                        item["eco"] = opening["eco"]
                    if opening.get("name"):
                        item["opening_name"] = opening["name"]
                    yield item
                return
    finally:
        if owns_client:
            await client.aclose()


# Rich bundled sample games: Kasparov's Immortal (brilliant rook sacrifice!) + a sharp rapid club game with clocks
SAMPLE_GAMES: list[dict[str, str]] = [
    {
        "external_id": "sample-kasparov-topalov-1999",
        "pgn": """[Event "Hoogovens Group A"]
[Site "Wijk aan Zee NED"]
[Date "1999.01.20"]
[White "Garry Kasparov"]
[Black "Veselin Topalov"]
[Result "1-0"]
[WhiteElo "2812"]
[BlackElo "2700"]
[ECO "B07"]
[TimeControl "7200+0"]

1. e4 d6 2. d4 Nf6 3. Nc3 g6 4. Be3 Bg7 5. Qd2 c6 6. f3 b5 7. Nge2 Nbd7 8. Bh6 Bxh6
9. Qxh6 Bb7 10. a3 e5 11. O-O-O Qe7 12. Kb1 a6 13. Nc1 O-O-O 14. Nb3 exd4 15. Rxd4 c5
16. Rd1 Nb6 17. g3 Kb8 18. Na5 Ba8 19. Bh3 d5 20. Qf4+ Ka7 21. Rhe1 d4 22. Nd5 Nbxd5
23. exd5 Qd6 24. Rxd4 cxd4 25. Re7+ Kb6 26. Qxd4+ Kxa5 27. b4+ Ka4 28. Qc3 Qxd5
29. Ra7 Bb7 30. Rxb7 Qc4 31. Qxf6 Kxa3 32. Qxa6+ Kxb4 33. c3+ Kxc3 34. Qa1+ Kd2
35. Qb2+ Kd1 36. Bf1 Rd2 37. Rd7 Rxd7 38. Bxc4 bxc4 39. Qxh8 Rd3 40. Qa8 c3
41. Qa4+ Ke1 42. f4 f5 43. Kc1 Rd2 44. Qa7 1-0""",
    },
    {
        "external_id": "sample-rapid-tactical-club",
        "pgn": """[Event "Local Rapid Practice"]
[Site "Vienna"]
[Date "2026.12.18"]
[White "ClubPlayer"]
[Black "TacticalGuest"]
[Result "0-1"]
[WhiteElo "1620"]
[BlackElo "1595"]
[ECO "C50"]
[TimeControl "600+0"]

1. e4 {[%clk 0:09:58]} e5 {[%clk 0:09:57]} 2. Nf3 {[%clk 0:09:54]} Nc6 {[%clk 0:09:53]}
3. Bc4 {[%clk 0:09:49]} Bc5 {[%clk 0:09:48]} 4. O-O {[%clk 0:09:41]} Nf6 {[%clk 0:09:40]}
5. d3 {[%clk 0:09:30]} d6 {[%clk 0:09:28]} 6. c3 {[%clk 0:09:15]} a6 {[%clk 0:09:12]}
7. Bb3 {[%clk 0:08:55]} Ba7 {[%clk 0:08:52]} 8. Nbd2 {[%clk 0:08:30]} O-O {[%clk 0:08:35]}
9. h3 {[%clk 0:08:02]} h6 {[%clk 0:08:11]} 10. Re1 {[%clk 0:07:38]} Re8 {[%clk 0:07:45]}
11. Nf1 {[%clk 0:07:05]} Be6 {[%clk 0:07:10]} 12. Ng3 {[%clk 0:06:20]} Qd7 {[%clk 0:06:15]}
13. Nh4 {[%clk 0:05:40]} d5 {[%clk 0:05:20]} 14. Qf3 {[%clk 0:04:45]} dxe4 {[%clk 0:04:50]}
15. dxe4 {[%clk 0:04:30]} Bxb3 {[%clk 0:04:10]} 16. axb3 {[%clk 0:04:22]} Qe6 {[%clk 0:03:20]}
17. Nhf5 {[%clk 0:03:40]} Ne7 {[%clk 0:02:15]} 18. Nxg7 {[%clk 0:02:55]} Kxg7 {[%clk 0:01:40]}
19. Bxh6+ {[%clk 0:02:20]} Kxh6 {[%clk 0:01:02]} 20. Qxf6+ {[%clk 0:02:05]} Qxf6 {[%clk 0:00:54]}
21. Nf5+ {[%clk 0:01:58]} Nxf5 {[%clk 0:00:35]} 22. exf5 {[%clk 0:01:55]} Qxf5 {[%clk 0:00:22]}
23. Re2 {[%clk 0:01:30]} Rg8 {[%clk 0:00:14]} 24. g4 {[%clk 0:00:58]} Qf3 {[%clk 0:00:09]}
25. Rae1 {[%clk 0:00:42]} Rxg4+ {[%clk 0:00:06]} 26. hxg4 {[%clk 0:00:38]} Qxg4+ {[%clk 0:00:04]}
27. Kf1 {[%clk 0:00:32]} Qh3+ {[%clk 0:00:03]} 28. Kg1 {[%clk 0:00:28]} Rg8# {[%clk 0:00:02]} 0-1""",
    },
]
