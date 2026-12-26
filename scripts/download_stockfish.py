#!/usr/bin/env python3
"""Download and verify the official Stockfish 19 Linux binary."""

from __future__ import annotations

import os
import shutil
import stat
import subprocess
import sys
import tarfile
import tempfile
import urllib.request
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
ENGINE_DIR = PROJECT_ROOT / "engines" / "stockfish"
TARGET_BIN = ENGINE_DIR / "stockfish"
STOCKFISH_URL = (
    "https://github.com/official-stockfish/Stockfish/releases/download/"
    "sf_19/stockfish-linux-x86-64-universal.tar.gz"
)


def probe_uci(binary: Path) -> str | None:
    """Run a quick UCI handshake on binary; return 'id name' or None if unusable."""
    try:
        proc = subprocess.run(
            [str(binary)],
            input="uci\nquit\n",
            capture_output=True,
            text=True,
            timeout=10,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if proc.returncode != 0 or "uciok" not in proc.stdout:
        return None
    for line in proc.stdout.splitlines():
        if line.startswith("id name "):
            return line[len("id name ") :].strip()
    return "Stockfish"


def find_candidates(root: Path) -> list[Path]:
    """Find executable Stockfish candidate binaries inside an extracted directory."""
    candidates: list[Path] = []
    for path in root.rglob("*"):
        if not path.is_file():
            continue
        name = path.name.lower()
        if "stockfish" not in name:
            continue
        if name.endswith((".tar.gz", ".zip", ".txt", ".md", ".nnue", ".cpp", ".h", ".o")):
            continue
        candidates.append(path)

    def sort_key(p: Path) -> tuple[int, str]:
        n = p.name.lower()
        if "bmi2" in n:
            return (0, n)
        if "avx2" in n:
            return (1, n)
        if "universal" in n or n == "stockfish":
            return (2, n)
        return (3, n)

    return sorted(candidates, key=sort_key)


def main() -> int:
    if TARGET_BIN.exists() and os.access(TARGET_BIN, os.X_OK):
        name = probe_uci(TARGET_BIN)
        if name:
            print(f"[ok] Existing verified engine: {name} at {TARGET_BIN}")
            return 0
        print(f"[warn] Existing {TARGET_BIN} failed UCI probe; re-downloading.")

    ENGINE_DIR.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="sf_dl_") as tmp_str:
        tmp = Path(tmp_str)
        archive = tmp / "stockfish.tar.gz"
        print(f"[dl] Downloading Stockfish 19 from {STOCKFISH_URL} ...")
        req = urllib.request.Request(
            STOCKFISH_URL, headers={"User-Agent": "ChessReviewLocal/1.0"}
        )
        with urllib.request.urlopen(req, timeout=180) as resp, open(archive, "wb") as out:
            shutil.copyfileobj(resp, out)
        print(f"[dl] Downloaded {archive.stat().st_size / (1024 * 1024):.1f} MiB")

        extract_dir = tmp / "extracted"
        extract_dir.mkdir()
        with tarfile.open(archive, "r:gz") as tf:
            tf.extractall(extract_dir, filter="data")

        candidates = find_candidates(extract_dir)
        if not candidates:
            print("[err] No Stockfish binary found in archive.", file=sys.stderr)
            return 1

        chosen: tuple[Path, str] | None = None
        for cand in candidates:
            cand.chmod(cand.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
            name = probe_uci(cand)
            if name:
                chosen = (cand, name)
                break
            print(f"[skip] Candidate failed UCI probe: {cand.name}")

        if not chosen:
            print("[err] No extracted binary passed UCI probe.", file=sys.stderr)
            return 1

        src_bin, engine_name = chosen
        shutil.copy2(src_bin, TARGET_BIN)
        TARGET_BIN.chmod(TARGET_BIN.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
        print(f"[ok] Installed {engine_name} -> {TARGET_BIN}")

    # Quick depth-12 smoke check
    check = subprocess.run(
        [str(TARGET_BIN)],
        input="uci\nsetoption name Threads value 4\nisready\nposition startpos\ngo depth 12\nquit\n",
        capture_output=True,
        text=True,
        timeout=20,
    )
    if check.returncode == 0 and "bestmove " in check.stdout:
        bm = next((l for l in check.stdout.splitlines() if l.startswith("bestmove ")), "")
        print(f"[ok] Smoke test passed: {bm}")
        return 0
    print("[err] Stockfish smoke test failed.", file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
