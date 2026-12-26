#!/usr/bin/env python3
"""Download Lichess ECO opening classification TSV files (A-E)."""

from __future__ import annotations

import shutil
import urllib.request
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
OPENINGS_DIR = PROJECT_ROOT / "data" / "openings"
BASE_URL = "https://raw.githubusercontent.com/lichess-org/chess-openings/master"
FILES = ["a.tsv", "b.tsv", "c.tsv", "d.tsv", "e.tsv"]


def main() -> int:
    OPENINGS_DIR.mkdir(parents=True, exist_ok=True)
    total_rows = 0
    for fname in FILES:
        dest = OPENINGS_DIR / fname
        if dest.exists() and dest.stat().st_size > 1000:
            rows = max(0, sum(1 for _ in dest.open(encoding="utf-8")) - 1)
            total_rows += rows
            print(f"[ok] {fname} already present ({rows} openings)")
            continue
        url = f"{BASE_URL}/{fname}"
        print(f"[dl] {url} -> {dest}")
        req = urllib.request.Request(url, headers={"User-Agent": "ChessReviewLocal/1.0"})
        with urllib.request.urlopen(req, timeout=60) as resp, open(dest, "wb") as out:
            shutil.copyfileobj(resp, out)
        rows = max(0, sum(1 for _ in dest.open(encoding="utf-8")) - 1)
        total_rows += rows
        print(f"[ok] {fname}: {rows} openings")
    print(f"[ok] Total ECO openings available: {total_rows}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
